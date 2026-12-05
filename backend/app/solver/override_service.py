"""Transactional Manual Roster Override & Independent Re-validation Service (Step 10B).

Allows authorized users (ADMIN, OPERATIONS_MANAGER) to apply targeted manual
modifications to persisted rosters without regenerating the entire monthly roster:
- Validates entity IDs, effective-dated assignments, qualifications, absences,
  operating calendars, holidays, shift rest/capacity, coverage bounds, and weekly-off
  quotas/fixed rules via the Step 6 independent validator (`validate_roster_solution`).
- Rejects edits to PUBLISHED, INFEASIBLE, FAILED, DRAFT, GENERATING, or SUPERSEDED runs.
- Never auto-approves pending replacement offs and never promotes DIAGNOSTIC runs to
  publishable.
- Commits updates to `roster_day_schedules`, `roster_assignments`, `roster_conflicts`,
  `roster_runs.notes`, and `roster_change_logs` atomically in one DB transaction.
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.models.auth import AppUser
from app.models.roster import (
    RosterApproval,
    RosterAssignment,
    RosterChangeLog,
    RosterConflict,
    RosterDaySchedule,
    RosterReplacementOffObligation,
    RosterRun,
)
from app.schemas.roster_schemas import (
    RosterChangeLogResponse,
    RosterManualEditItem,
    RosterOverrideResponse,
    RosterOverridesRequest,
)
from app.solver.boundary_context import deserialize_prior_month_context_from_notes
from app.solver.data_loader import SchedulingInputData, load_scheduling_data
from app.solver.independent_validator import (
    _is_process_operating_independently,
    _resolve_coverage_on_date,
    validate_roster_solution,
)
from app.solver.lexicographic_solver import (
    ExtractedCoverageShortage,
    ExtractedDaySchedule,
    ExtractedProcessAssignment,
    RosterSolveResult,
    SolverStatistics,
    StageExecutionResult,
)
from app.solver.model_builder import (
    ModelConfig,
    PendingReplacementOffObligation,
    PriorMonthEmployeeContext,
    ProposedReplacementOffRequirement,
)
from app.solver.orchestrator import _load_active_employee_qualifications
from app.solver.persistence import _json_default, _to_decimal
from app.solver.pre_solver_validator import ValidationIssue
from app.solver.result_mapper import MAX_CONFLICT_CODE_LENGTH, map_roster_result
from app.solver.run_reader import _safe_parse_notes, get_roster_run_detail


# =============================================================================
# STRUCTURED DOMAIN EXCEPTIONS FOR STEP 10B
# =============================================================================

class RosterRunNotFoundError(Exception):
    """Raised when `roster_run_id` does not exist."""


class RosterImmutableError(Exception):
    """Raised when attempting to modify a PUBLISHED roster directly."""

    def __init__(self, roster_run_id: int, message: str):
        super().__init__(message)
        self.roster_run_id = roster_run_id
        self.message = message


class RosterOverrideValidationError(Exception):
    """Raised with structured violations and coverage impact when a proposed override is invalid."""

    def __init__(
        self,
        roster_run_id: int,
        code: str,
        message: str,
        violations: Optional[List[Dict[str, Any]]] = None,
        coverage_impact: Optional[List[Dict[str, Any]]] = None,
    ):
        super().__init__(message)
        self.roster_run_id = roster_run_id
        self.code = code
        self.message = message
        self.violations = violations or []
        self.coverage_impact = coverage_impact or []

    def to_detail(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "roster_run_id": self.roster_run_id,
            "is_valid": False,
            "is_publishable": False,
            "error_count": len(self.violations),
            "violations": self.violations,
            "coverage_impact": self.coverage_impact,
        }


# =============================================================================
# IN-MEMORY WORKING STATE HELPERS
# =============================================================================

@dataclass
class _WorkingScheduleState:
    db_row: RosterDaySchedule
    day_schedule_id: int
    employee_id: str
    work_date: date
    status: str
    shift_id: Optional[str]
    assigned_minutes: int
    modified: bool = False


@dataclass
class _WorkingAssignmentState:
    db_row: Optional[RosterAssignment]
    roster_assignment_id: Optional[int]
    employee_id: str
    work_date: date
    brand_id: str
    process_id: str
    shift_id: str
    assigned_minutes: int
    is_backup: bool
    is_manual_override: bool
    assignment_role: Optional[str] = None
    modified: bool = False
    deleted: bool = False


@dataclass
class _PendingAuditIntent:
    entity_type: str
    entity_id: Optional[str]
    schedule_ref: Optional[_WorkingScheduleState]
    assignment_ref: Optional[_WorkingAssignmentState]
    before_data: Dict[str, Any]
    after_data: Dict[str, Any]
    reason: Optional[str]


def _parse_iso_date_safe(val: Any) -> Optional[date]:
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val)
        except ValueError:
            return None
    return None


def _reconstruct_model_config(mode: str, notes: Dict[str, Any]) -> ModelConfig:
    raw_cfg = notes.get("model_config")
    if isinstance(raw_cfg, dict):
        try:
            cfg = ModelConfig(
                mode=mode,
                allow_multi_brand_per_shift=bool(raw_cfg.get("allow_multi_brand_per_shift", True)),
                max_brands_per_employee_per_day=raw_cfg.get("max_brands_per_employee_per_day"),
                weekly_off_quota_mode=str(raw_cfg.get("weekly_off_quota_mode", "EXACT")),
                capacity_counts_full_shift_hours=bool(raw_cfg.get("capacity_counts_full_shift_hours", True)),
                trailing_partial_week_policy=str(raw_cfg.get("trailing_partial_week_policy", "PROPORTIONAL")),
                holiday_on_fixed_off_policy=str(
                    raw_cfg.get("holiday_on_fixed_off_policy", "COMPENSATORY_ROLLOVER")
                ),
            )
            cfg.validate()
            return cfg
        except Exception:
            pass
    return ModelConfig(mode=mode)


def _reconstruct_prior_context_and_replacements(
    db: Session,
    roster_run_id: int,
    run_start_date: date,
    notes: Dict[str, Any],
) -> Tuple[Dict[str, PriorMonthEmployeeContext], List[ProposedReplacementOffRequirement]]:
    prior_ctx: Dict[str, PriorMonthEmployeeContext] = {}
    carried_by_emp: Dict[str, List[PendingReplacementOffObligation]] = {}
    saved_replacements: List[ProposedReplacementOffRequirement] = []

    raw_reps = notes.get("replacement_off_requirements")
    notes_by_key: Dict[Tuple[str, date], Dict[str, Any]] = {}
    if isinstance(raw_reps, list):
        for r in raw_reps:
            if isinstance(r, dict) and r.get("employee_id"):
                hd = _parse_iso_date_safe(r.get("holiday_date"))
                if hd is not None:
                    notes_by_key[(str(r["employee_id"]), hd)] = r

    db_obs = list(
        db.scalars(
            select(RosterReplacementOffObligation)
            .filter(
                or_(
                    RosterReplacementOffObligation.roster_run_id == roster_run_id,
                    RosterReplacementOffObligation.origin_roster_run_id == roster_run_id,
                )
            )
            .order_by(RosterReplacementOffObligation.holiday_date.asc(), RosterReplacementOffObligation.obligation_id.asc())
        ).all()
    )

    if db_obs:
        for ob in db_obs:
            meta = notes_by_key.get((ob.employee_id, ob.holiday_date), {})
            cand_dates = [
                d for d in (_parse_iso_date_safe(x) for x in (meta.get("eligible_candidate_dates") or []))
                if d is not None
            ]
            checks_val = tuple(str(c) for c in (meta.get("validation_checks_required") or (
                "COVERAGE",
                "EMPLOYEE_CAPACITY",
                "WEEKLY_OFF_RULES",
                "AVAILABILITY",
            )))
            is_carried = bool(ob.is_carried_over or ob.holiday_date < run_start_date)
            saved_replacements.append(
                ProposedReplacementOffRequirement(
                    employee_id=ob.employee_id,
                    holiday_date=ob.holiday_date,
                    holiday_id=ob.holiday_id,
                    holiday_name=ob.holiday_name,
                    status=ob.status,
                    auto_approved_comp_off=False,
                    is_carried_over=is_carried,
                    eligible_candidate_dates=cand_dates,
                    requires_carry_forward_review=ob.requires_carry_forward_review,
                    reason=ob.source_reason,
                    validation_checks_required=checks_val,
                    obligation_id=int(ob.obligation_id),
                    selected_replacement_date=ob.selected_replacement_date,
                )
            )
            if is_carried:
                carried_by_emp.setdefault(ob.employee_id, []).append(
                    PendingReplacementOffObligation(
                        employee_id=ob.employee_id,
                        holiday_date=ob.holiday_date,
                        holiday_id=ob.holiday_id,
                        holiday_name=ob.holiday_name,
                        status=ob.status,
                        auto_approved_comp_off=False,
                        reason=ob.source_reason,
                        obligation_id=int(ob.obligation_id),
                        selected_replacement_date=ob.selected_replacement_date,
                    )
                )
    elif isinstance(raw_reps, list):
        for r in raw_reps:
            if not isinstance(r, dict):
                continue
            emp_id = r.get("employee_id")
            h_date = _parse_iso_date_safe(r.get("holiday_date"))
            if not emp_id or h_date is None:
                continue
            is_carried = bool(r.get("is_carried_over", False))
            status_val = str(r.get("status") or "PENDING_MANAGER_SELECTION")
            auto_app = bool(r.get("auto_approved_comp_off", False))
            reason_val = str(r.get("reason") or "PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF")
            sel_date = _parse_iso_date_safe(r.get("selected_replacement_date"))
            ob_id_val = r.get("obligation_id")
            cand_dates = [
                d for d in (_parse_iso_date_safe(x) for x in (r.get("eligible_candidate_dates") or []))
                if d is not None
            ]
            checks_val = tuple(str(c) for c in (r.get("validation_checks_required") or []))
            saved_replacements.append(
                ProposedReplacementOffRequirement(
                    employee_id=str(emp_id),
                    holiday_date=h_date,
                    holiday_id=r.get("holiday_id"),
                    holiday_name=r.get("holiday_name"),
                    status=status_val,
                    auto_approved_comp_off=auto_app,
                    is_carried_over=is_carried,
                    eligible_candidate_dates=cand_dates,
                    requires_carry_forward_review=bool(r.get("requires_carry_forward_review", False)),
                    reason=reason_val,
                    validation_checks_required=checks_val,
                    obligation_id=int(ob_id_val) if ob_id_val is not None else None,
                    selected_replacement_date=sel_date,
                )
            )
            if is_carried:
                carried_by_emp.setdefault(str(emp_id), []).append(
                    PendingReplacementOffObligation(
                        employee_id=str(emp_id),
                        holiday_date=h_date,
                        holiday_id=r.get("holiday_id"),
                        holiday_name=r.get("holiday_name"),
                        status=status_val,
                        auto_approved_comp_off=auto_app,
                        reason=reason_val,
                        obligation_id=int(ob_id_val) if ob_id_val is not None else None,
                        selected_replacement_date=sel_date,
                    )
                )

    prior_ctx = deserialize_prior_month_context_from_notes(notes, carried_by_emp)
    return prior_ctx, saved_replacements


def _make_violation(
    code: str,
    message: str,
    *,
    category: str = "MANUAL_OVERRIDE",
    severity: str = "ERROR",
    employee_id: Optional[str] = None,
    conflict_date: Optional[date] = None,
    brand_id: Optional[str] = None,
    process_id: Optional[str] = None,
    shift_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "category": category,
        "message": message,
        "employee_id": employee_id,
        "conflict_date": conflict_date.isoformat() if conflict_date else None,
        "brand_id": brand_id,
        "process_id": process_id,
        "shift_id": shift_id,
        "details": details,
    }


def _issue_to_violation(issue: ValidationIssue) -> Dict[str, Any]:
    return _make_violation(
        issue.code,
        issue.message,
        category=issue.category,
        severity=issue.severity,
        employee_id=issue.employee_id,
        conflict_date=issue.conflict_date,
        brand_id=issue.brand_id,
        process_id=issue.process_id,
        shift_id=issue.shift_id,
        details=issue.details,
    )


def _compute_slot_staff_counts(
    assignments: List[_WorkingAssignmentState],
) -> Dict[Tuple[str, str, date], Set[str]]:
    counts: Dict[Tuple[str, str, date], Set[str]] = {}
    for a in assignments:
        if not a.deleted:
            counts.setdefault((a.brand_id, a.process_id, a.work_date), set()).add(a.employee_id)
    return counts


def _compute_coverage_shortages_and_impact(
    data: SchedulingInputData,
    before_counts: Dict[Tuple[str, str, date], Set[str]],
    after_counts: Dict[Tuple[str, str, date], Set[str]],
    touched_dates: Set[date],
) -> Tuple[
    Dict[Tuple[str, str, date], int],
    Dict[Tuple[str, str, date], int],
    List[ExtractedCoverageShortage],
    List[Dict[str, Any]],
]:
    before_shortages: Dict[Tuple[str, str, date], int] = {}
    after_shortages: Dict[Tuple[str, str, date], int] = {}
    extracted_shortages: List[ExtractedCoverageShortage] = []
    impact_rows: List[Dict[str, Any]] = []

    all_bps = sorted(
        set(data.working_rules.keys())
        | set(data.coverage_requirements.keys())
        | {(k[0], k[1]) for k in before_counts}
        | {(k[0], k[1]) for k in after_counts}
    )

    for d in sorted(data.dates):
        for brand_id, process_id in all_bps:
            key = (brand_id, process_id, d)
            b_staff = len(before_counts.get(key, set()))
            a_staff = len(after_counts.get(key, set()))
            is_op = _is_process_operating_independently(data, brand_id, process_id, d)
            cov = _resolve_coverage_on_date(data, brand_id, process_id, d) if is_op else None

            if not is_op:
                before_shortages[key] = 0
                after_shortages[key] = 0
                if b_staff != a_staff or (d in touched_dates and a_staff > 0):
                    impact_rows.append(
                        {
                            "brand_id": brand_id,
                            "process_id": process_id,
                            "work_date": d.isoformat(),
                            "is_operating": False,
                            "minimum_staff": 0,
                            "maximum_staff": None,
                            "before_assigned_staff": b_staff,
                            "proposed_assigned_staff": a_staff,
                            "before_shortage": 0,
                            "proposed_shortage": 0,
                            "proposed_status": "OVERSTAFFED" if a_staff > 0 else "CLOSED",
                        }
                    )
                continue

            min_staff = cov.minimum_staff if cov is not None else 0
            max_staff = cov.maximum_staff if cov is not None else None
            b_short = max(0, min_staff - b_staff)
            a_short = max(0, min_staff - a_staff)
            before_shortages[key] = b_short
            after_shortages[key] = a_short

            if a_short > 0:
                extracted_shortages.append(
                    ExtractedCoverageShortage(
                        brand_id=brand_id,
                        process_id=process_id,
                        work_date=d,
                        required_min_staff=min_staff,
                        assigned_staff=a_staff,
                        shortage_headcount=a_short,
                    )
                )

            overstaffed = (max_staff is not None and a_staff > max_staff)
            if b_staff != a_staff or (d in touched_dates and (a_short > 0 or overstaffed)):
                status_str = "UNDERSTAFFED" if a_short > 0 else ("OVERSTAFFED" if overstaffed else "MET")
                impact_rows.append(
                    {
                        "brand_id": brand_id,
                        "process_id": process_id,
                        "work_date": d.isoformat(),
                        "is_operating": True,
                        "minimum_staff": min_staff,
                        "maximum_staff": max_staff,
                        "before_assigned_staff": b_staff,
                        "proposed_assigned_staff": a_staff,
                        "before_shortage": b_short,
                        "proposed_shortage": a_short,
                        "proposed_status": status_str,
                    }
                )

    return before_shortages, after_shortages, extracted_shortages, impact_rows


def _resolve_role_and_duration_mins(
    data: SchedulingInputData,
    employee_id: str,
    work_date: date,
    brand_id: str,
    process_id: str,
    requested_role_label: Optional[str],
    violations: List[Dict[str, Any]],
) -> Tuple[bool, str, int]:
    """Check role against active EmployeeAssignment rules and compute process workload minutes."""
    matching_recs = [
        asgn
        for asgn in data.assignments
        if asgn.is_active
        and asgn.employee_id == employee_id
        and asgn.brand_id == brand_id
        and asgn.process_id == process_id
        and asgn.valid_from <= work_date
        and (asgn.valid_to is None or asgn.valid_to >= work_date)
    ]

    if matching_recs:
        if any(rec.is_backup for rec in matching_recs):
            resolved_role = "BACKUP"
        elif any(rec.assignment_type == "TEMPORARY" for rec in matching_recs):
            resolved_role = "TEMPORARY"
        else:
            resolved_role = "PRIMARY"
        expected_backup = (resolved_role == "BACKUP")
        if requested_role_label is not None:
            if requested_role_label not in {"PRIMARY", "BACKUP", "TEMPORARY"}:
                violations.append(
                    _make_violation(
                        "UNSUPPORTED_ASSIGNMENT_ROLE",
                        (
                            f"Employee {employee_id} assignment to ({brand_id}, {process_id}) on {work_date} "
                            f"requested unsupported role '{requested_role_label}'."
                        ),
                        category="ELIGIBILITY",
                        employee_id=employee_id,
                        conflict_date=work_date,
                        brand_id=brand_id,
                        process_id=process_id,
                    )
                )
            elif requested_role_label != resolved_role:
                violations.append(
                    _make_violation(
                        "ASSIGNMENT_ROLE_NOT_PERMITTED",
                        (
                            f"Employee {employee_id} assignment to ({brand_id}, {process_id}) on {work_date} "
                            f"requires '{resolved_role}', cannot override to '{requested_role_label}'."
                        ),
                        category="ELIGIBILITY",
                        employee_id=employee_id,
                        conflict_date=work_date,
                        brand_id=brand_id,
                        process_id=process_id,
                    )
                )
    else:
        expected_backup = (requested_role_label == "BACKUP")
        resolved_role = requested_role_label or "PRIMARY"

    cov_req = _resolve_coverage_on_date(data, brand_id, process_id, work_date)
    if cov_req is not None:
        mins = cov_req.required_minutes_per_employee
    elif process_id in data.processes:
        mins = int(round(data.processes[process_id].default_daily_hours * 60))
    else:
        mins = 0

    return expected_backup, resolved_role, mins


# =============================================================================
# PUBLIC SERVICE ENTRY POINT
# =============================================================================

def apply_roster_overrides(
    db: Session,
    roster_run_id: int,
    request: RosterOverridesRequest,
    current_user: AppUser,
) -> RosterOverrideResponse:
    """Validate and atomically persist manual roster overrides with independent re-validation."""
    run = db.scalars(
        select(RosterRun)
        .filter(RosterRun.roster_run_id == roster_run_id)
        .with_for_update()
    ).first()
    if run is None:
        raise RosterRunNotFoundError(f"Roster run {roster_run_id} was not found.")

    if run.status in {"PUBLISHED", "SUPERSEDED"} or run.published_at is not None:
        raise RosterImmutableError(
            roster_run_id,
            f"Roster run {roster_run_id} has status '{run.status}' and is immutable; create a new version instead.",
        )

    if run.status not in {"OPTIMAL", "FEASIBLE"}:
        raise RosterOverrideValidationError(
            roster_run_id,
            code="RUN_NOT_EDITABLE_IN_STATUS",
            message=(
                f"Roster run {roster_run_id} has status '{run.status}' and cannot accept manual overrides."
            ),
            violations=[
                _make_violation(
                    "RUN_NOT_EDITABLE_IN_STATUS",
                    f"Only OPTIMAL or FEASIBLE rosters can be edited manually (got status='{run.status}').",
                )
            ],
        )

    sched_rows = list(
        db.scalars(
            select(RosterDaySchedule)
            .filter(RosterDaySchedule.roster_run_id == roster_run_id)
            .order_by(RosterDaySchedule.employee_id, RosterDaySchedule.work_date)
        ).all()
    )
    if not sched_rows:
        raise RosterOverrideValidationError(
            roster_run_id,
            code="NO_DAY_SCHEDULES_TO_EDIT",
            message=f"Roster run {roster_run_id} contains no persisted daily schedules to edit.",
            violations=[
                _make_violation(
                    "NO_DAY_SCHEDULES_TO_EDIT",
                    "Run has no persisted day schedules.",
                )
            ],
        )

    asg_rows = list(
        db.scalars(
            select(RosterAssignment)
            .filter(RosterAssignment.roster_run_id == roster_run_id)
            .order_by(
                RosterAssignment.work_date,
                RosterAssignment.employee_id,
                RosterAssignment.brand_id,
                RosterAssignment.process_id,
            )
        ).all()
    )

    notes, _ = _safe_parse_notes(run.notes)
    is_v2_run = str(notes.get("solver_engine") or "v1") == "v2"
    region_code = str(notes.get("region_code") or "IN-MH")
    year = run.roster_month.year
    month = run.roster_month.month

    if is_v2_run:
        from app.solver_v2.data_loader import load_v2_scheduling_data

        data = load_v2_scheduling_data(session=db, year=year, month=month, region_code=region_code)
        employee_qualifications = data.employee_qualifications
    else:
        data = load_scheduling_data(session=db, year=year, month=month, region_code=region_code)
        employee_qualifications = _load_active_employee_qualifications(db)
    model_config = _reconstruct_model_config(run.mode, notes)
    prior_context, saved_replacements = _reconstruct_prior_context_and_replacements(
        db=db,
        roster_run_id=roster_run_id,
        run_start_date=data.start_date,
        notes=notes,
    )

    valid_dates = set(data.dates)

    # Build mutable in-memory snapshots (leaving original ORM rows untouched until commit)
    working_schedules: Dict[Tuple[str, date], _WorkingScheduleState] = {}
    sched_by_id: Dict[int, _WorkingScheduleState] = {}
    for row in sched_rows:
        state = _WorkingScheduleState(
            db_row=row,
            day_schedule_id=int(row.day_schedule_id),
            employee_id=row.employee_id,
            work_date=row.work_date,
            status=row.status,
            shift_id=row.shift_id,
            assigned_minutes=int(round(float(row.assigned_hours or 0.0) * 60)),
        )
        working_schedules[(row.employee_id, row.work_date)] = state
        sched_by_id[int(row.day_schedule_id)] = state

    working_assignments: List[_WorkingAssignmentState] = []
    asg_by_id: Dict[int, _WorkingAssignmentState] = {}
    for row in asg_rows:
        # Preserve persisted historical role snapshot verbatim (do not re-derive from current master data)
        saved_role = row.assignment_role
        state = _WorkingAssignmentState(
            db_row=row,
            roster_assignment_id=int(row.roster_assignment_id),
            employee_id=row.employee_id,
            work_date=row.work_date,
            brand_id=row.brand_id,
            process_id=row.process_id,
            shift_id=row.shift_id or "",
            assigned_minutes=int(round(float(row.assigned_hours or 0.0) * 60)),
            is_backup=(saved_role == "BACKUP"),
            is_manual_override=bool(row.is_manual_override),
            assignment_role=saved_role,
        )
        working_assignments.append(state)
        asg_by_id[int(row.roster_assignment_id)] = state

    before_counts = _compute_slot_staff_counts(working_assignments)

    # Apply requested edits sequentially in memory while validating references
    pre_violations: List[Dict[str, Any]] = []
    audit_intents: List[_PendingAuditIntent] = []
    touched_dates: Set[date] = set()

    def _active_emp_day_assignments(emp_id: str, d: date) -> List[_WorkingAssignmentState]:
        return [a for a in working_assignments if not a.deleted and a.employee_id == emp_id and a.work_date == d]

    for idx, edit in enumerate(request.edits):
        touched_dates.add(edit.work_date)
        edit_reason = edit.reason if edit.reason is not None else request.reason

        if edit.employee_id not in data.employees:
            pre_violations.append(
                _make_violation(
                    "INVALID_OR_INACTIVE_EMPLOYEE",
                    f"Edit #{idx + 1}: Employee '{edit.employee_id}' does not exist or is not ACTIVE.",
                    category="ELIGIBILITY",
                    employee_id=edit.employee_id,
                    conflict_date=edit.work_date,
                )
            )
            continue

        if edit.work_date not in valid_dates:
            pre_violations.append(
                _make_violation(
                    "OUT_OF_PERIOD_DATE",
                    f"Edit #{idx + 1}: Date {edit.work_date} is outside roster month {year}-{month:02d}.",
                    category="CALENDAR",
                    employee_id=edit.employee_id,
                    conflict_date=edit.work_date,
                )
            )
            continue

        sched = working_schedules.get((edit.employee_id, edit.work_date))
        if sched is None:
            pre_violations.append(
                _make_violation(
                    "MISSING_DAY_SCHEDULE_TARGET",
                    f"Edit #{idx + 1}: No day schedule exists for {edit.employee_id} on {edit.work_date}.",
                    category="ROSTER_STRUCTURE",
                    employee_id=edit.employee_id,
                    conflict_date=edit.work_date,
                )
            )
            continue

        if edit.day_schedule_id is not None:
            ref_sched = sched_by_id.get(edit.day_schedule_id)
            if (
                ref_sched is None
                or ref_sched.employee_id != edit.employee_id
                or ref_sched.work_date != edit.work_date
            ):
                pre_violations.append(
                    _make_violation(
                        "INVALID_DAY_SCHEDULE_REFERENCE",
                        (
                            f"Edit #{idx + 1}: day_schedule_id={edit.day_schedule_id} does not match "
                            f"({edit.employee_id}, {edit.work_date}) in run {roster_run_id}."
                        ),
                        category="ROSTER_STRUCTURE",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                    )
                )
                continue

        if edit.shift_id is not None:
            sh_obj = data.shifts.get(edit.shift_id)
            if sh_obj is None or not sh_obj.is_active:
                pre_violations.append(
                    _make_violation(
                        "INVALID_OR_INACTIVE_SHIFT",
                        f"Edit #{idx + 1}: Shift '{edit.shift_id}' does not exist or is inactive.",
                        category="ROSTER_STRUCTURE",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                        shift_id=edit.shift_id,
                    )
                )
                continue

        # Validate brand/process IDs if referenced
        bad_bp = False
        for bp_kind, b_val, p_val in (
            ("target", edit.brand_id, edit.process_id),
            ("source", edit.source_brand_id, edit.source_process_id),
        ):
            if b_val is not None and (b_val not in data.brands or not data.brands[b_val].active):
                pre_violations.append(
                    _make_violation(
                        "INVALID_OR_INACTIVE_BRAND",
                        f"Edit #{idx + 1}: Brand '{b_val}' ({bp_kind}) does not exist or is inactive.",
                        category="ROSTER_STRUCTURE",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                        brand_id=b_val,
                    )
                )
                bad_bp = True
            if p_val is not None and (p_val not in data.processes or not data.processes[p_val].active):
                pre_violations.append(
                    _make_violation(
                        "INVALID_OR_INACTIVE_PROCESS",
                        f"Edit #{idx + 1}: Process '{p_val}' ({bp_kind}) does not exist or is inactive.",
                        category="ROSTER_STRUCTURE",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                        process_id=p_val,
                    )
                )
                bad_bp = True
        if edit.assignments:
            for item in edit.assignments:
                if item.brand_id not in data.brands or not data.brands[item.brand_id].active:
                    pre_violations.append(
                        _make_violation(
                            "INVALID_OR_INACTIVE_BRAND",
                            f"Edit #{idx + 1}: Brand '{item.brand_id}' does not exist or is inactive.",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                            brand_id=item.brand_id,
                        )
                    )
                    bad_bp = True
                if item.process_id not in data.processes or not data.processes[item.process_id].active:
                    pre_violations.append(
                        _make_violation(
                            "INVALID_OR_INACTIVE_PROCESS",
                            f"Edit #{idx + 1}: Process '{item.process_id}' does not exist or is inactive.",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                            process_id=item.process_id,
                        )
                    )
                    bad_bp = True
        if bad_bp:
            continue

        # -----------------------------------------------------------------
        # EDIT TYPE 1: DAY_STATUS
        # -----------------------------------------------------------------
        if edit.edit_type == "DAY_STATUS":
            if edit.status is None:
                pre_violations.append(
                    _make_violation(
                        "MISSING_TARGET_STATUS",
                        f"Edit #{idx + 1}: DAY_STATUS edit requires `status`.",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                    )
                )
                continue

            day_asgs_before = _active_emp_day_assignments(edit.employee_id, edit.work_date)
            before_snap = {
                "edit_type": "DAY_STATUS",
                "employee_id": edit.employee_id,
                "work_date": edit.work_date.isoformat(),
                "status": sched.status,
                "shift_id": sched.shift_id,
                "assignments": [
                    {"brand_id": a.brand_id, "process_id": a.process_id, "shift_id": a.shift_id}
                    for a in day_asgs_before
                ],
            }

            if edit.status == "WORK":
                target_shift_id = edit.shift_id or sched.shift_id
                if not target_shift_id:
                    pre_violations.append(
                        _make_violation(
                            "MISSING_SHIFT_FOR_WORK_STATUS",
                            f"Edit #{idx + 1}: Transitioning ({edit.employee_id}, {edit.work_date}) to WORK requires `shift_id`.",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                sched.status = "WORK"
                sched.shift_id = target_shift_id
                sched.modified = True

                for existing_a in day_asgs_before:
                    if existing_a.shift_id != target_shift_id:
                        existing_a.shift_id = target_shift_id
                        existing_a.is_manual_override = True
                        existing_a.modified = True

                if edit.assignments is not None:
                    # Replace day's process allocations cleanly with supplied list
                    for old_a in day_asgs_before:
                        old_a.deleted = True
                    seen_inline: Set[Tuple[str, str]] = set()
                    for item in edit.assignments:
                        bp_key = (item.brand_id, item.process_id)
                        if bp_key in seen_inline:
                            pre_violations.append(
                                _make_violation(
                                    "DUPLICATE_PROCESS_ASSIGNMENT",
                                    f"Edit #{idx + 1}: Duplicate ({item.brand_id}, {item.process_id}) in inline assignments.",
                                    category="ROSTER_STRUCTURE",
                                    employee_id=edit.employee_id,
                                    conflict_date=edit.work_date,
                                    brand_id=item.brand_id,
                                    process_id=item.process_id,
                                )
                            )
                            continue
                        seen_inline.add(bp_key)
                        is_bkp, resolved_role, mins = _resolve_role_and_duration_mins(
                            data,
                            edit.employee_id,
                            edit.work_date,
                            item.brand_id,
                            item.process_id,
                            item.role_label,
                            pre_violations,
                        )
                        working_assignments.append(
                            _WorkingAssignmentState(
                                db_row=None,
                                roster_assignment_id=None,
                                employee_id=edit.employee_id,
                                work_date=edit.work_date,
                                brand_id=item.brand_id,
                                process_id=item.process_id,
                                shift_id=target_shift_id,
                                assigned_minutes=mins,
                                is_backup=is_bkp,
                                is_manual_override=True,
                                assignment_role=resolved_role,
                                modified=True,
                            )
                        )
            else:
                if edit.shift_id is not None or edit.assignments:
                    pre_violations.append(
                        _make_violation(
                            "NON_WORK_DAY_HAS_SHIFT_OR_ASSIGNMENT",
                            f"Edit #{idx + 1}: Non-WORK status '{edit.status}' cannot specify `shift_id` or `assignments`.",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                sched.status = edit.status
                sched.shift_id = None
                sched.assigned_minutes = 0
                sched.modified = True
                for old_a in day_asgs_before:
                    old_a.deleted = True

            after_day_asgs = _active_emp_day_assignments(edit.employee_id, edit.work_date)
            audit_intents.append(
                _PendingAuditIntent(
                    entity_type="ROSTER_DAY_SCHEDULE",
                    entity_id=str(sched.day_schedule_id),
                    schedule_ref=sched,
                    assignment_ref=None,
                    before_data=before_snap,
                    after_data={
                        "edit_type": "DAY_STATUS",
                        "employee_id": edit.employee_id,
                        "work_date": edit.work_date.isoformat(),
                        "status": sched.status,
                        "shift_id": sched.shift_id,
                        "assignments": [
                            {"brand_id": a.brand_id, "process_id": a.process_id, "shift_id": a.shift_id}
                            for a in after_day_asgs
                        ],
                    },
                    reason=edit_reason,
                )
            )
            continue

        # -----------------------------------------------------------------
        # EDIT TYPE 2: SHIFT
        # -----------------------------------------------------------------
        if edit.edit_type == "SHIFT":
            if not edit.shift_id:
                pre_violations.append(
                    _make_violation(
                        "MISSING_TARGET_SHIFT",
                        f"Edit #{idx + 1}: SHIFT edit requires `shift_id`.",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                    )
                )
                continue
            if sched.status != "WORK":
                pre_violations.append(
                    _make_violation(
                        "CANNOT_SET_SHIFT_ON_NON_WORK_DAY",
                        f"Edit #{idx + 1}: Cannot assign shift '{edit.shift_id}' when {edit.employee_id} status is '{sched.status}' on {edit.work_date}.",
                        category="ROSTER_STRUCTURE",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                        shift_id=edit.shift_id,
                    )
                )
                continue

            before_shift = sched.shift_id
            sched.shift_id = edit.shift_id
            sched.modified = True
            day_asgs = _active_emp_day_assignments(edit.employee_id, edit.work_date)
            for a in day_asgs:
                a.shift_id = edit.shift_id
                a.is_manual_override = True
                a.modified = True

            audit_intents.append(
                _PendingAuditIntent(
                    entity_type="ROSTER_DAY_SCHEDULE",
                    entity_id=str(sched.day_schedule_id),
                    schedule_ref=sched,
                    assignment_ref=None,
                    before_data={
                        "edit_type": "SHIFT",
                        "employee_id": edit.employee_id,
                        "work_date": edit.work_date.isoformat(),
                        "shift_id": before_shift,
                    },
                    after_data={
                        "edit_type": "SHIFT",
                        "employee_id": edit.employee_id,
                        "work_date": edit.work_date.isoformat(),
                        "shift_id": edit.shift_id,
                        "updated_assignment_count": len(day_asgs),
                    },
                    reason=edit_reason,
                )
            )
            continue

        # -----------------------------------------------------------------
        # EDIT TYPE 3: ASSIGNMENT (ADD / REPLACE / REMOVE / UPDATE_ROLE)
        # -----------------------------------------------------------------
        if edit.edit_type == "ASSIGNMENT":
            if sched.status != "WORK" or not sched.shift_id:
                pre_violations.append(
                    _make_violation(
                        "ASSIGNMENT_EDIT_REQUIRES_WORK_DAY",
                        (
                            f"Edit #{idx + 1}: Cannot modify process assignments for ({edit.employee_id}, {edit.work_date}) "
                            f"when schedule status is '{sched.status}' (set DAY_STATUS to WORK with a shift first)."
                        ),
                        category="ROSTER_STRUCTURE",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                    )
                )
                continue

            if edit.shift_id is not None and edit.shift_id != sched.shift_id:
                pre_violations.append(
                    _make_violation(
                        "ASSIGNMENT_SHIFT_MISMATCH",
                        (
                            f"Edit #{idx + 1}: Assignment shift '{edit.shift_id}' does not match day schedule shift "
                            f"'{sched.shift_id}' for ({edit.employee_id}, {edit.work_date})."
                        ),
                        category="ROSTER_STRUCTURE",
                        employee_id=edit.employee_id,
                        conflict_date=edit.work_date,
                        shift_id=edit.shift_id,
                    )
                )
                continue

            day_asgs = _active_emp_day_assignments(edit.employee_id, edit.work_date)

            def _resolve_existing_asg() -> Optional[_WorkingAssignmentState]:
                if edit.roster_assignment_id is not None:
                    ref = asg_by_id.get(edit.roster_assignment_id)
                    if (
                        ref is None
                        or ref.deleted
                        or ref.employee_id != edit.employee_id
                        or ref.work_date != edit.work_date
                    ):
                        return None
                    return ref
                src_b = edit.source_brand_id or (edit.brand_id if edit.action in {"REMOVE", "UPDATE_ROLE"} else None)
                src_p = edit.source_process_id or (edit.process_id if edit.action in {"REMOVE", "UPDATE_ROLE"} else None)
                if src_b and src_p:
                    for candidate in day_asgs:
                        if candidate.brand_id == src_b and candidate.process_id == src_p:
                            return candidate
                return None

            if edit.action == "ADD":
                if not edit.brand_id or not edit.process_id:
                    pre_violations.append(
                        _make_violation(
                            "MISSING_ASSIGNMENT_TARGET",
                            f"Edit #{idx + 1}: ASSIGNMENT ADD requires `brand_id` and `process_id`.",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                if any(a.brand_id == edit.brand_id and a.process_id == edit.process_id for a in day_asgs):
                    pre_violations.append(
                        _make_violation(
                            "DUPLICATE_PROCESS_ASSIGNMENT",
                            f"Edit #{idx + 1}: Employee {edit.employee_id} already assigned to ({edit.brand_id}, {edit.process_id}) on {edit.work_date}.",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                            brand_id=edit.brand_id,
                            process_id=edit.process_id,
                        )
                    )
                    continue
                is_bkp, resolved_role, mins = _resolve_role_and_duration_mins(
                    data,
                    edit.employee_id,
                    edit.work_date,
                    edit.brand_id,
                    edit.process_id,
                    edit.role_label,
                    pre_violations,
                )
                new_asg = _WorkingAssignmentState(
                    db_row=None,
                    roster_assignment_id=None,
                    employee_id=edit.employee_id,
                    work_date=edit.work_date,
                    brand_id=edit.brand_id,
                    process_id=edit.process_id,
                    shift_id=sched.shift_id,
                    assigned_minutes=mins,
                    is_backup=is_bkp,
                    is_manual_override=True,
                    assignment_role=resolved_role,
                    modified=True,
                )
                working_assignments.append(new_asg)
                audit_intents.append(
                    _PendingAuditIntent(
                        entity_type="ROSTER_ASSIGNMENT",
                        entity_id=None,
                        schedule_ref=None,
                        assignment_ref=new_asg,
                        before_data={
                            "edit_type": "ASSIGNMENT",
                            "action": "ADD",
                            "employee_id": edit.employee_id,
                            "work_date": edit.work_date.isoformat(),
                            "assigned": False,
                        },
                        after_data={
                            "edit_type": "ASSIGNMENT",
                            "action": "ADD",
                            "employee_id": edit.employee_id,
                            "work_date": edit.work_date.isoformat(),
                            "brand_id": edit.brand_id,
                            "process_id": edit.process_id,
                            "shift_id": sched.shift_id,
                            "role_label": resolved_role,
                            "assigned_hours": round(mins / 60.0, 2),
                        },
                        reason=edit_reason,
                    )
                )

            elif edit.action == "REMOVE":
                target_asg = _resolve_existing_asg()
                if target_asg is None:
                    pre_violations.append(
                        _make_violation(
                            "INVALID_ASSIGNMENT_REFERENCE",
                            f"Edit #{idx + 1}: Target assignment to REMOVE was not found for ({edit.employee_id}, {edit.work_date}).",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                target_asg.deleted = True
                audit_intents.append(
                    _PendingAuditIntent(
                        entity_type="ROSTER_ASSIGNMENT",
                        entity_id=str(target_asg.roster_assignment_id) if target_asg.roster_assignment_id else None,
                        schedule_ref=None,
                        assignment_ref=None,
                        before_data={
                            "edit_type": "ASSIGNMENT",
                            "action": "REMOVE",
                            "employee_id": edit.employee_id,
                            "work_date": edit.work_date.isoformat(),
                            "brand_id": target_asg.brand_id,
                            "process_id": target_asg.process_id,
                            "shift_id": target_asg.shift_id,
                            "role_label": target_asg.assignment_role or "UNKNOWN",
                            "assigned_hours": round(target_asg.assigned_minutes / 60.0, 2),
                        },
                        after_data={
                            "edit_type": "ASSIGNMENT",
                            "action": "REMOVE",
                            "employee_id": edit.employee_id,
                            "work_date": edit.work_date.isoformat(),
                            "deleted": True,
                        },
                        reason=edit_reason,
                    )
                )

            elif edit.action == "REPLACE":
                if not edit.brand_id or not edit.process_id:
                    pre_violations.append(
                        _make_violation(
                            "MISSING_ASSIGNMENT_TARGET",
                            f"Edit #{idx + 1}: ASSIGNMENT REPLACE requires target `brand_id` and `process_id`.",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                target_asg = _resolve_existing_asg()
                if target_asg is None:
                    pre_violations.append(
                        _make_violation(
                            "INVALID_ASSIGNMENT_REFERENCE",
                            f"Edit #{idx + 1}: Target assignment to REPLACE requires valid `roster_assignment_id` or `source_brand_id`/`source_process_id`.",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                if any(
                    a is not target_asg and a.brand_id == edit.brand_id and a.process_id == edit.process_id
                    for a in day_asgs
                ):
                    pre_violations.append(
                        _make_violation(
                            "DUPLICATE_PROCESS_ASSIGNMENT",
                            f"Edit #{idx + 1}: Employee {edit.employee_id} already has ({edit.brand_id}, {edit.process_id}) on {edit.work_date}.",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                            brand_id=edit.brand_id,
                            process_id=edit.process_id,
                        )
                    )
                    continue

                is_bkp, resolved_role, mins = _resolve_role_and_duration_mins(
                    data,
                    edit.employee_id,
                    edit.work_date,
                    edit.brand_id,
                    edit.process_id,
                    edit.role_label,
                    pre_violations,
                )
                before_snap = {
                    "edit_type": "ASSIGNMENT",
                    "action": "REPLACE",
                    "employee_id": edit.employee_id,
                    "work_date": edit.work_date.isoformat(),
                    "brand_id": target_asg.brand_id,
                    "process_id": target_asg.process_id,
                    "shift_id": target_asg.shift_id,
                    "role_label": target_asg.assignment_role or "UNKNOWN",
                    "assigned_hours": round(target_asg.assigned_minutes / 60.0, 2),
                }
                target_asg.brand_id = edit.brand_id
                target_asg.process_id = edit.process_id
                target_asg.assigned_minutes = mins
                target_asg.is_backup = is_bkp
                target_asg.assignment_role = resolved_role
                target_asg.is_manual_override = True
                target_asg.modified = True

                audit_intents.append(
                    _PendingAuditIntent(
                        entity_type="ROSTER_ASSIGNMENT",
                        entity_id=str(target_asg.roster_assignment_id) if target_asg.roster_assignment_id else None,
                        schedule_ref=None,
                        assignment_ref=target_asg,
                        before_data=before_snap,
                        after_data={
                            "edit_type": "ASSIGNMENT",
                            "action": "REPLACE",
                            "employee_id": edit.employee_id,
                            "work_date": edit.work_date.isoformat(),
                            "brand_id": edit.brand_id,
                            "process_id": edit.process_id,
                            "shift_id": target_asg.shift_id,
                            "role_label": resolved_role,
                            "assigned_hours": round(mins / 60.0, 2),
                        },
                        reason=edit_reason,
                    )
                )

            elif edit.action == "UPDATE_ROLE":
                if not edit.role_label:
                    pre_violations.append(
                        _make_violation(
                            "MISSING_TARGET_ROLE",
                            f"Edit #{idx + 1}: UPDATE_ROLE requires `role_label` ('PRIMARY' or 'BACKUP').",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                target_asg = _resolve_existing_asg()
                if target_asg is None:
                    pre_violations.append(
                        _make_violation(
                            "INVALID_ASSIGNMENT_REFERENCE",
                            f"Edit #{idx + 1}: Target assignment for UPDATE_ROLE was not found for ({edit.employee_id}, {edit.work_date}).",
                            category="ROSTER_STRUCTURE",
                            employee_id=edit.employee_id,
                            conflict_date=edit.work_date,
                        )
                    )
                    continue
                is_bkp, resolved_role, _ = _resolve_role_and_duration_mins(
                    data,
                    edit.employee_id,
                    edit.work_date,
                    target_asg.brand_id,
                    target_asg.process_id,
                    edit.role_label,
                    pre_violations,
                )
                prev_role = target_asg.assignment_role or "UNKNOWN"
                target_asg.is_backup = is_bkp
                target_asg.assignment_role = resolved_role
                target_asg.is_manual_override = True
                target_asg.modified = True
                audit_intents.append(
                    _PendingAuditIntent(
                        entity_type="ROSTER_ASSIGNMENT",
                        entity_id=str(target_asg.roster_assignment_id) if target_asg.roster_assignment_id else None,
                        schedule_ref=None,
                        assignment_ref=target_asg,
                        before_data={
                            "edit_type": "ASSIGNMENT",
                            "action": "UPDATE_ROLE",
                            "employee_id": edit.employee_id,
                            "work_date": edit.work_date.isoformat(),
                            "brand_id": target_asg.brand_id,
                            "process_id": target_asg.process_id,
                            "role_label": prev_role,
                        },
                        after_data={
                            "edit_type": "ASSIGNMENT",
                            "action": "UPDATE_ROLE",
                            "employee_id": edit.employee_id,
                            "work_date": edit.work_date.isoformat(),
                            "brand_id": target_asg.brand_id,
                            "process_id": target_asg.process_id,
                            "role_label": resolved_role,
                        },
                        reason=edit_reason,
                    )
                )

    after_counts = _compute_slot_staff_counts(working_assignments)
    before_shortages, after_shortages, extracted_shortages, impact_rows = _compute_coverage_shortages_and_impact(
        data, before_counts, after_counts, touched_dates
    )

    if pre_violations:
        raise RosterOverrideValidationError(
            roster_run_id,
            code="INVALID_EDIT_REQUEST",
            message=f"Manual override rejected with {len(pre_violations)} validation error(s); no changes were saved.",
            violations=pre_violations,
            coverage_impact=impact_rows,
        )

    # Recompute schedule workload minutes cleanly & assemble ExtractedDaySchedule / ExtractedProcessAssignment
    active_assignments = [a for a in working_assignments if not a.deleted]
    asg_by_emp_date_mins: Dict[Tuple[str, date], int] = {}
    for a in active_assignments:
        asg_by_emp_date_mins[(a.employee_id, a.work_date)] = (
            asg_by_emp_date_mins.get((a.employee_id, a.work_date), 0) + a.assigned_minutes
        )

    extracted_schedules: List[ExtractedDaySchedule] = []
    for key in sorted(working_schedules.keys()):
        st = working_schedules[key]
        if st.status == "WORK":
            recomp_mins = asg_by_emp_date_mins.get(key, 0)
            if recomp_mins != st.assigned_minutes:
                st.assigned_minutes = recomp_mins
                st.modified = True
            sh = data.shifts.get(st.shift_id) if st.shift_id else None
            net_mins = sh.net_work_minutes if sh else 0
            net_hours = sh.net_work_hours if sh else 0.0
            buf_mins = net_mins - st.assigned_minutes if sh else 0
            buf_hours = round(buf_mins / 60.0, 2) if sh else 0.0
        else:
            net_mins, net_hours, buf_mins, buf_hours = 0, 0.0, 0, 0.0
            if st.assigned_minutes != 0:
                st.assigned_minutes = 0
                st.modified = True

        abs_rec = data.get_absence(st.employee_id, st.work_date)
        extracted_schedules.append(
            ExtractedDaySchedule(
                employee_id=st.employee_id,
                work_date=st.work_date,
                status=st.status,
                shift_id=st.shift_id,
                assigned_hours=round(st.assigned_minutes / 60.0, 2),
                assigned_minutes=st.assigned_minutes,
                shift_net_hours=net_hours,
                shift_net_minutes=net_mins,
                buffer_hours=buf_hours,
                buffer_minutes=buf_mins,
                absence_source_id=abs_rec.source_id if abs_rec else None,
            )
        )

    extracted_assignments: List[ExtractedProcessAssignment] = [
        ExtractedProcessAssignment(
            employee_id=a.employee_id,
            work_date=a.work_date,
            brand_id=a.brand_id,
            process_id=a.process_id,
            shift_id=a.shift_id,
            assignment_status="WORK",
            assigned_hours=round(a.assigned_minutes / 60.0, 2),
            assigned_minutes=a.assigned_minutes,
            is_backup=a.is_backup,
            assignment_role=a.assignment_role,
        )
        for a in sorted(active_assignments, key=lambda x: (x.work_date, x.employee_id, x.brand_id, x.process_id))
    ]

    # Reconstruct Stage/Stats context strictly for Step 6 & 7 without invoking OR-Tools
    stage_objs: List[StageExecutionResult] = []
    if isinstance(notes.get("stage_results"), list):
        for s_dict in notes["stage_results"]:
            if isinstance(s_dict, dict):
                try:
                    stage_objs.append(StageExecutionResult(**s_dict))
                except Exception:
                    pass
    stats_obj = SolverStatistics()
    if isinstance(notes.get("solver_statistics"), dict):
        try:
            stats_obj = SolverStatistics(**notes["solver_statistics"])
        except Exception:
            pass

    proposed_solve_result = RosterSolveResult(
        mode=run.mode,
        status=run.solver_status or run.status,
        has_solution=True,
        solver_feasible=bool(notes.get("solver_feasible", True)),
        solver_optimal=bool(notes.get("solver_optimal", run.solver_status == "OPTIMAL")),
        is_publishable=False,  # Always reset pending fresh independent validation
        objective_value=float(run.objective_value) if run.objective_value is not None else None,
        runtime_seconds=float(run.solver_time_seconds or 0.0),
        stage_results=stage_objs,
        statistics=stats_obj,
        day_schedules=extracted_schedules,
        assignments=extracted_assignments,
        coverage_shortages=extracted_shortages if run.mode == "DIAGNOSTIC" else [],
        replacement_off_requirements=saved_replacements,
    )

    # Step 6: Independent Roster Validation on full proposed roster (dispatch by engine)
    v2_extra_notes: Optional[Dict[str, Any]] = None
    if is_v2_run:
        from app.solver_v2.lifecycle import map_v2_candidate_result, validate_v2_candidate

        validation_result, v2_solve_res = validate_v2_candidate(
            data=data,
            mode=run.mode,
            notes=notes,
            solver_status=run.solver_status or run.status,
            objective_value=float(run.objective_value) if run.objective_value is not None else None,
            runtime_seconds=float(run.solver_time_seconds or 0.0),
            extracted_schedules=extracted_schedules,
            extracted_assignments=extracted_assignments,
            coverage_shortages=extracted_shortages if run.mode == "DIAGNOSTIC" else [],
            replacement_off_requirements=saved_replacements,
            prior_context=prior_context,
        )
    else:
        validation_result = validate_roster_solution(
            data=data,
            solve_result=proposed_solve_result,
            model_config=model_config,
            prior_month_context=prior_context,
            employee_qualifications=employee_qualifications,
        )

    blocking_violations: List[Dict[str, Any]] = []
    if run.mode == "STRICT":
        if not validation_result.is_valid:
            blocking_violations = [_issue_to_violation(i) for i in validation_result.blocking_errors]
    else:
        # In DIAGNOSTIC mode, all non-shortage hard errors block edits, AND any newly created or worsened shortage blocks edits
        for i in validation_result.blocking_errors:
            if i.code not in {"COVERAGE_UNDERSTAFFED", "COVERAGE_SHORTAGE_HEADCOUNT"}:
                blocking_violations.append(_issue_to_violation(i))
            elif i.brand_id and i.process_id and i.conflict_date:
                bp_key = (i.brand_id, i.process_id, i.conflict_date)
                if after_shortages.get(bp_key, 0) > before_shortages.get(bp_key, 0):
                    blocking_violations.append(_issue_to_violation(i))

    if blocking_violations:
        raise RosterOverrideValidationError(
            roster_run_id,
            code="MANUAL_OVERRIDE_VALIDATION_FAILED",
            message=(
                f"Proposed manual override violates {len(blocking_violations)} hard scheduling constraint(s); "
                "no changes were persisted."
            ),
            violations=blocking_violations,
            coverage_impact=impact_rows,
        )

    # Step 7: Re-map conflicts, coverage, workloads, ledgers & publishability
    if is_v2_run:
        mapped, v2_extra_notes = map_v2_candidate_result(
            data=data,
            solve_result=v2_solve_res,
            validation_result=validation_result,
            prior_context=prior_context,
            coverage_shortages=extracted_shortages if run.mode == "DIAGNOSTIC" else [],
            notes=notes,
        )
    else:
        mapped = map_roster_result(
            data=data,
            solve_result=proposed_solve_result,
            validation_result=validation_result,
            pre_solver_result=None,
        )

    # Defense-in-depth publishability enforcement
    if run.mode == "DIAGNOSTIC":
        mapped.is_publishable = False
        mapped.publishability_reason = "Diagnostic rosters are never publishable."
    else:
        mapped.is_publishable = (
            mapped.is_publishable
            and mapped.mode == "STRICT"
            and mapped.is_valid
            and mapped.independent_validation_completed
            and validation_result.is_valid
            and validation_result.is_publishable
        )

    # -----------------------------------------------------------------
    # Single Atomic DB Transaction Commit
    # -----------------------------------------------------------------
    try:
        # 1. Remove deleted assignments first and flush to avoid unique-key collision during swaps
        deleted_rows = [a.db_row for a in working_assignments if a.deleted and a.db_row is not None]
        if deleted_rows:
            for d_row in deleted_rows:
                db.delete(d_row)
            db.flush()

        # 2. Apply modified schedules in-place
        for st in working_schedules.values():
            if st.modified:
                st.db_row.status = st.status
                st.db_row.shift_id = st.shift_id
                st.db_row.assigned_hours = _to_decimal(round(st.assigned_minutes / 60.0, 2), scale=2) or Decimal("0.00")

        # 3. Apply modified / inserted assignments
        inserted_assignments: List[_WorkingAssignmentState] = []
        for a in working_assignments:
            if a.deleted:
                continue
            hrs_dec = _to_decimal(round(a.assigned_minutes / 60.0, 2), scale=2) or Decimal("0.00")
            if a.db_row is None:
                new_db_row = RosterAssignment(
                    roster_run_id=roster_run_id,
                    employee_id=a.employee_id,
                    brand_id=a.brand_id,
                    process_id=a.process_id,
                    work_date=a.work_date,
                    shift_id=a.shift_id,
                    assignment_status="WORK",
                    assignment_role=a.assignment_role,
                    assigned_hours=hrs_dec,
                    is_manual_override=True,
                )
                db.add(new_db_row)
                a.db_row = new_db_row
                inserted_assignments.append(a)
            elif a.modified:
                a.db_row.brand_id = a.brand_id
                a.db_row.process_id = a.process_id
                a.db_row.shift_id = a.shift_id
                a.db_row.assignment_role = a.assignment_role
                a.db_row.assigned_hours = hrs_dec
                a.db_row.is_manual_override = a.is_manual_override

        db.flush()  # Populate PKs for newly inserted RosterAssignments before creating change logs
        for a in inserted_assignments:
            if a.db_row is not None:
                a.roster_assignment_id = int(a.db_row.roster_assignment_id)

        # 4. Refresh persisted RosterConflicts cleanly
        db.execute(delete(RosterConflict).where(RosterConflict.roster_run_id == roster_run_id))
        if mapped.conflicts:
            db.add_all(
                [
                    RosterConflict(
                        roster_run_id=roster_run_id,
                        conflict_code=c.conflict_code[:MAX_CONFLICT_CODE_LENGTH],
                        severity=c.severity,
                        brand_id=c.brand_id,
                        process_id=c.process_id,
                        employee_id=c.employee_id,
                        conflict_date=c.conflict_date,
                        required_value=_to_decimal(c.required_value, scale=2),
                        actual_value=_to_decimal(c.actual_value, scale=2),
                        message=c.message,
                        resolution_status=c.resolution_status,
                    )
                    for c in mapped.conflicts
                ]
            )

        # 5. Update `roster_runs.notes` preserving prior metadata + updating validation & ledgers
        updated_notes = dict(notes)
        updated_notes.update(
            {
                "region_code": region_code,
                "pre_solver_valid": bool(notes.get("pre_solver_valid", True)),
                "validation_status": mapped.validation_status,
                "independent_validation_completed": True,
                "is_valid": mapped.is_valid,
                "is_publishable": mapped.is_publishable,
                "publishability_reason": mapped.publishability_reason,
                "solver_feasible": mapped.solver_feasible,
                "solver_optimal": mapped.solver_optimal,
                "model_config": asdict(model_config),
                "summary": asdict(mapped.summary),
                "replacement_off_requirements": [asdict(r) for r in mapped.replacement_off_requirements],
                "weekly_off_ledgers": {
                    emp_id: {
                        "prior_carry_forward_sevenths": l.prior_carry_forward_sevenths,
                        "current_period_accrual_sevenths": l.current_period_accrual_sevenths,
                        "total_accrued_sevenths": l.total_accrued_sevenths,
                        "remaining_required_offs": l.remaining_required_offs,
                        "fixed_absorbed_adjustment": l.fixed_absorbed_adjustment,
                        "pending_replacement_offs_count": l.pending_replacement_offs_count,
                        "post_replacement_fractional_balance_sevenths": l.post_replacement_fractional_balance_sevenths,
                        "ending_fractional_balance_sevenths": l.ending_fractional_balance_sevenths,
                    }
                    for emp_id, l in mapped.weekly_off_ledgers.items()
                },
                "has_manual_overrides": True,
                "manual_override_count": int(notes.get("manual_override_count", 0) or 0) + len(audit_intents),
                "last_manual_edit_at": datetime.now(timezone.utc).isoformat(),
                "last_manual_edit_by": current_user.username,
            }
        )
        if v2_extra_notes:
            updated_notes.update(v2_extra_notes)
        updated_notes.pop("cold_start_acknowledgement", None)
        if notes.get("approval_status") in {"PENDING_APPROVAL", "APPROVED"}:
            updated_notes["approval_status"] = "INVALIDATED"
            updated_notes["approval_invalidated_at"] = datetime.now(timezone.utc).isoformat()
            pending_apprs = list(
                db.scalars(
                    select(RosterApproval).filter(
                        RosterApproval.roster_run_id == roster_run_id,
                        RosterApproval.decision == "PENDING",
                    )
                ).all()
            )
            now_edit = datetime.now(timezone.utc)
            for appr in pending_apprs:
                appr.decision = "REJECTED"
                appr.approver_user_id = current_user.user_id
                appr.approver_employee_id = current_user.employee_id
                appr.approver_snapshot = f"{current_user.username} ({current_user.role})"[:100]
                appr.decided_at = now_edit
                appr.comments = "Invalidated by manual roster edit before publishing."
        run.notes = json.dumps(updated_notes, default=_json_default)
        run.published_at = None

        # 6. Insert structured audit logs in `roster_change_logs`
        actor_snapshot = f"{current_user.username} ({current_user.role})"[:100]
        change_log_rows: List[RosterChangeLog] = []
        for intent in audit_intents:
            resolved_entity_id = intent.entity_id
            if resolved_entity_id is None and intent.assignment_ref and intent.assignment_ref.roster_assignment_id:
                resolved_entity_id = str(intent.assignment_ref.roster_assignment_id)
            after_payload = dict(intent.after_data)
            after_payload["validation_status"] = mapped.validation_status
            after_payload["is_publishable"] = mapped.is_publishable

            change_log_rows.append(
                RosterChangeLog(
                    roster_run_id=roster_run_id,
                    changed_by=current_user.employee_id,
                    changed_by_user_id=current_user.user_id,
                    changer_snapshot=actor_snapshot,
                    change_type="MANUAL_EDIT",
                    entity_type=intent.entity_type,
                    entity_id=resolved_entity_id[:50] if resolved_entity_id else None,
                    before_data=intent.before_data,
                    after_data=after_payload,
                    reason=intent.reason,
                )
            )
        if change_log_rows:
            db.add_all(change_log_rows)

        db.commit()
        for cl in change_log_rows:
            db.refresh(cl)
    except Exception:
        db.rollback()
        raise

    # Return complete fresh Step 10A detail view + applied audit logs
    detail = get_roster_run_detail(db=db, roster_run_id=roster_run_id)
    assert detail is not None
    return RosterOverrideResponse(
        **detail.model_dump(),
        applied_changes_count=len(change_log_rows),
        change_logs=[RosterChangeLogResponse.model_validate(cl) for cl in change_log_rows],
    )

