"""Replacement Weekly-Off Management Service (Module 3 Step 10C).

Provides manager-controlled listing, live candidate feasibility evaluation, and
atomic date selection for `PENDING_MANAGER_SELECTION` replacement weekly-off
obligations stored in `roster_replacement_off_obligations`:
- Authoritative DB state comes from `roster_replacement_off_obligations`.
- Supports cross-month carry-forward without duplication (`origin_roster_run_id`
  preserved permanently; `roster_run_id` points to the active run).
- Validates candidate dates live against absences, holidays, fixed weekly offs,
  duplicate selections, employee capacity, weekly-off quotas, and brand/process
  coverage using the Step 6 independent validator (`validate_roster_solution`).
- Uses `SELECT ... FOR UPDATE` row locking to prevent concurrent double resolution
  and commits schedule/assignment/obligation/conflict/notes/audit changes in one
  atomic PostgreSQL transaction (never touching `comp_offs`).
"""

from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.auth import AppUser
from app.models.master import Employee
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
    PersistedDayScheduleResponse,
    ReplacementOffCandidateCheckResponse,
    ReplacementOffItemResponse,
    ReplacementOffListResponse,
    ReplacementOffResolutionResponse,
    ReplacementOffSelectRequest,
    RosterChangeLogResponse,
)
from app.solver.boundary_context import deserialize_prior_month_context_from_notes
from app.solver.data_loader import SchedulingInputData, load_scheduling_data
from app.solver.independent_validator import validate_roster_solution
from app.solver.lexicographic_solver import (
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
from app.solver.override_service import (
    _compute_coverage_shortages_and_impact,
    _compute_slot_staff_counts,
    _make_violation,
    _parse_iso_date_safe,
    _reconstruct_model_config,
    _WorkingAssignmentState,
)
from app.solver.persistence import _json_default, _to_decimal
from app.solver.result_mapper import MAX_CONFLICT_CODE_LENGTH, map_roster_result
from app.solver.run_reader import _safe_parse_notes


# =============================================================================
# DOMAIN EXCEPTIONS (TRANSLATED BY FASTAPI ROUTE HANDLERS)
# =============================================================================

class ReplacementOffNotFoundError(Exception):
    """Raised when the roster run or replacement-off obligation does not exist for that run."""


class ReplacementOffConflictError(Exception):
    """Raised when run immutability, status, carry-forward ownership, or lock state blocks selection."""

    def __init__(self, code: str, message: str, roster_run_id: int, obligation_id: Optional[int] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.roster_run_id = roster_run_id
        self.obligation_id = obligation_id


class ReplacementOffValidationError(Exception):
    """Raised when selecting a replacement date violates hard scheduling constraints."""

    def __init__(
        self,
        roster_run_id: int,
        obligation_id: int,
        code: str,
        message: str,
        violations: Optional[List[Dict[str, Any]]] = None,
        coverage_impact: Optional[List[Dict[str, Any]]] = None,
    ):
        super().__init__(message)
        self.roster_run_id = roster_run_id
        self.obligation_id = obligation_id
        self.code = code
        self.message = message
        self.violations = violations or []
        self.coverage_impact = coverage_impact or []

    def to_detail(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "roster_run_id": self.roster_run_id,
            "obligation_id": self.obligation_id,
            "is_valid": False,
            "is_publishable": False,
            "error_count": len(self.violations),
            "violations": self.violations,
            "coverage_impact": self.coverage_impact,
        }


# =============================================================================
# SHARED INTERNAL SIMULATION & VALIDATION HELPERS
# =============================================================================

def _build_prior_context_from_db_rows(
    data: SchedulingInputData,
    notes: Dict[str, Any],
    all_run_obs: List[RosterReplacementOffObligation],
) -> Dict[str, PriorMonthEmployeeContext]:
    """Reconstruct prior-month carry-forward ledger context + authoritative DB obligations."""
    prior_ctx: Dict[str, PriorMonthEmployeeContext] = {}
    carried_by_emp: Dict[str, List[PendingReplacementOffObligation]] = {}

    for ob in all_run_obs:
        is_carried = bool(ob.is_carried_over or ob.holiday_date < data.start_date)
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

    return deserialize_prior_month_context_from_notes(notes, carried_by_emp)


def _db_ob_to_proposed(
    ob: RosterReplacementOffObligation,
    run_start_date: date,
    *,
    override_status: Optional[str] = None,
    override_selected_date: Optional[date] = None,
) -> ProposedReplacementOffRequirement:
    return ProposedReplacementOffRequirement(
        employee_id=ob.employee_id,
        holiday_date=ob.holiday_date,
        holiday_id=ob.holiday_id,
        holiday_name=ob.holiday_name,
        status=override_status or ob.status,
        auto_approved_comp_off=False,
        is_carried_over=bool(ob.is_carried_over or ob.holiday_date < run_start_date),
        eligible_candidate_dates=[],
        requires_carry_forward_review=ob.requires_carry_forward_review,
        reason=ob.source_reason,
        validation_checks_required=("COVERAGE", "EMPLOYEE_CAPACITY", "WEEKLY_OFF_RULES", "AVAILABILITY"),
        obligation_id=int(ob.obligation_id),
        selected_replacement_date=(
            override_selected_date if override_selected_date is not None else ob.selected_replacement_date
        ),
    )


def _load_run_state_for_replacement_check(
    db: Session,
    run: RosterRun,
) -> Tuple[
    Dict[str, Any],
    str,
    SchedulingInputData,
    Dict[str, Set[str]],
    ModelConfig,
    List[RosterDaySchedule],
    List[RosterAssignment],
    List[RosterReplacementOffObligation],
    List[StageExecutionResult],
    SolverStatistics,
]:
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

    sched_rows = list(
        db.scalars(
            select(RosterDaySchedule)
            .options(joinedload(RosterDaySchedule.employee).joinedload(Employee.pod))
            .filter(RosterDaySchedule.roster_run_id == run.roster_run_id)
            .order_by(RosterDaySchedule.employee_id, RosterDaySchedule.work_date)
        ).all()
    )
    asg_rows = list(
        db.scalars(
            select(RosterAssignment)
            .filter(RosterAssignment.roster_run_id == run.roster_run_id)
            .order_by(
                RosterAssignment.work_date,
                RosterAssignment.employee_id,
                RosterAssignment.brand_id,
                RosterAssignment.process_id,
            )
        ).all()
    )
    all_run_obs = list(
        db.scalars(
            select(RosterReplacementOffObligation)
            .options(joinedload(RosterReplacementOffObligation.employee).joinedload(Employee.pod))
            .filter(
                or_(
                    RosterReplacementOffObligation.roster_run_id == run.roster_run_id,
                    RosterReplacementOffObligation.origin_roster_run_id == run.roster_run_id,
                )
            )
            .order_by(
                RosterReplacementOffObligation.holiday_date.asc(),
                RosterReplacementOffObligation.obligation_id.asc(),
            )
        ).all()
    )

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

    return (
        notes,
        region_code,
        data,
        employee_qualifications,
        model_config,
        sched_rows,
        asg_rows,
        all_run_obs,
        stage_objs,
        stats_obj,
    )


def _simulate_replacement_selection(
    *,
    run: RosterRun,
    notes: Dict[str, Any],
    data: SchedulingInputData,
    employee_qualifications: Dict[str, Set[str]],
    model_config: ModelConfig,
    sched_rows: List[RosterDaySchedule],
    asg_rows: List[RosterAssignment],
    all_run_obs: List[RosterReplacementOffObligation],
    stage_objs: List[StageExecutionResult],
    stats_obj: SolverStatistics,
    target_ob: RosterReplacementOffObligation,
    target_date: date,
) -> Tuple[
    List[Dict[str, Any]],
    List[Dict[str, Any]],
    Any,
    Optional[RosterSolveResult],
    List[RosterAssignment],
]:
    """Validate selecting `target_date` for `target_ob` in memory without modifying DB rows."""
    emp_id = target_ob.employee_id
    pre_violations: List[Dict[str, Any]] = []

    if emp_id not in data.employees:
        pre_violations.append(
            _make_violation(
                "INVALID_OR_INACTIVE_EMPLOYEE",
                f"Employee '{emp_id}' does not exist or is not ACTIVE.",
                category="ELIGIBILITY",
                employee_id=emp_id,
                conflict_date=target_date,
            )
        )
        return pre_violations, [], None, None, []

    if not (data.start_date <= target_date <= data.end_date):
        pre_violations.append(
            _make_violation(
                "OUT_OF_PERIOD_DATE",
                (
                    f"Selected replacement date {target_date} is outside roster month "
                    f"{data.year}-{data.month:02d} ({data.start_date}..{data.end_date})."
                ),
                category="CALENDAR",
                employee_id=emp_id,
                conflict_date=target_date,
            )
        )
        return pre_violations, [], None, None, []

    if target_date < target_ob.holiday_date:
        pre_violations.append(
            _make_violation(
                "REPLACEMENT_DATE_BEFORE_HOLIDAY",
                f"Replacement date {target_date} cannot precede holiday date {target_ob.holiday_date}.",
                category="WEEKLY_OFF_POLICY",
                employee_id=emp_id,
                conflict_date=target_date,
            )
        )
        return pre_violations, [], None, None, []

    sched_by_key: Dict[Tuple[str, date], RosterDaySchedule] = {
        (s.employee_id, s.work_date): s for s in sched_rows
    }
    target_sched = sched_by_key.get((emp_id, target_date))
    if target_sched is None:
        pre_violations.append(
            _make_violation(
                "MISSING_DAY_SCHEDULE_TARGET",
                f"No day schedule exists for {emp_id} on {target_date}.",
                category="ROSTER_STRUCTURE",
                employee_id=emp_id,
                conflict_date=target_date,
            )
        )
        return pre_violations, [], None, None, []

    if data.get_absence(emp_id, target_date) is not None or target_sched.status in {"LEAVE", "COMP_OFF", "UNAVAILABLE"}:
        pre_violations.append(
            _make_violation(
                "REPLACEMENT_OFF_ON_UNAVAILABLE_OR_LEAVE_DAY",
                (
                    f"Date {target_date} is unavailable for replacement off "
                    f"(schedule status '{target_sched.status}' / approved leave or comp-off)."
                ),
                category="AVAILABILITY",
                employee_id=emp_id,
                conflict_date=target_date,
            )
        )

    if data.is_public_holiday(target_date) or target_sched.status == "HOLIDAY":
        pre_violations.append(
            _make_violation(
                "REPLACEMENT_OFF_ON_PUBLIC_HOLIDAY",
                f"Date {target_date} is a public holiday and cannot serve as a replacement weekly off.",
                category="HOLIDAY",
                employee_id=emp_id,
                conflict_date=target_date,
            )
        )

    pol_target = data.get_weekly_off_policy(emp_id, target_date)
    if (
        pol_target is not None
        and pol_target.policy_type == "FIXED"
        and target_date.weekday() in set(pol_target.fixed_weekdays)
    ) or target_sched.status == "WEEKLY_OFF":
        pre_violations.append(
            _make_violation(
                "REPLACEMENT_OFF_ON_EXISTING_OR_FIXED_WEEKLY_OFF",
                f"Date {target_date} is already a weekly off or fixed weekly-off weekday for {emp_id}.",
                category="WEEKLY_OFF_POLICY",
                employee_id=emp_id,
                conflict_date=target_date,
            )
        )

    for other_ob in all_run_obs:
        if (
            int(other_ob.obligation_id) != int(target_ob.obligation_id)
            and other_ob.employee_id == emp_id
            and other_ob.status == "RESOLVED"
            and other_ob.selected_replacement_date == target_date
        ):
            pre_violations.append(
                _make_violation(
                    "DUPLICATE_REPLACEMENT_OFF_DATE_SELECTION",
                    f"Date {target_date} is already selected for obligation {other_ob.obligation_id} ({emp_id}).",
                    category="WEEKLY_OFF_POLICY",
                    employee_id=emp_id,
                    conflict_date=target_date,
                )
            )

    if pre_violations:
        return pre_violations, [], None, None, []

    # Build lightweight in-memory working copy for full Step 6 independent validation
    before_working_asgs: List[_WorkingAssignmentState] = []
    after_working_asgs: List[_WorkingAssignmentState] = []
    removed_db_asgs: List[RosterAssignment] = []

    for row in asg_rows:
        mins = int(round(float(row.assigned_hours or 0.0) * 60))
        saved_role = row.assignment_role or data.get_assignment_role_label(
            row.employee_id, row.work_date, row.brand_id, row.process_id
        )
        ws = _WorkingAssignmentState(
            db_row=row,
            roster_assignment_id=int(row.roster_assignment_id),
            employee_id=row.employee_id,
            work_date=row.work_date,
            brand_id=row.brand_id,
            process_id=row.process_id,
            shift_id=row.shift_id,
            assigned_minutes=mins,
            is_backup=(saved_role == "BACKUP"),
            is_manual_override=bool(row.is_manual_override),
            assignment_role=saved_role,
        )
        before_working_asgs.append(ws)
        if row.employee_id == emp_id and row.work_date == target_date:
            removed_db_asgs.append(row)
        else:
            after_working_asgs.append(ws)

    before_counts = _compute_slot_staff_counts(before_working_asgs)
    after_counts = _compute_slot_staff_counts(after_working_asgs)
    before_shortages, after_shortages, extracted_shortages, impact_rows = _compute_coverage_shortages_and_impact(
        data, before_counts, after_counts, {target_date}
    )

    extracted_schedules: List[ExtractedDaySchedule] = []
    for row in sched_rows:
        is_target = (row.employee_id == emp_id and row.work_date == target_date)
        eff_status = "WEEKLY_OFF" if is_target else row.status
        eff_shift_id = None if is_target else row.shift_id
        eff_mins = 0 if is_target else int(round(float(row.assigned_hours or 0.0) * 60))

        sh = data.shifts.get(eff_shift_id) if (eff_status == "WORK" and eff_shift_id) else None
        net_mins = sh.net_work_minutes if sh else 0
        net_hours = sh.net_work_hours if sh else 0.0
        buf_mins = max(0, net_mins - eff_mins) if (eff_status == "WORK" and sh) else 0
        buf_hours = round(buf_mins / 60.0, 2) if (eff_status == "WORK" and sh) else 0.0

        abs_rec = data.get_absence(row.employee_id, row.work_date)
        extracted_schedules.append(
            ExtractedDaySchedule(
                employee_id=row.employee_id,
                work_date=row.work_date,
                status=eff_status,
                shift_id=eff_shift_id,
                assigned_hours=round(eff_mins / 60.0, 2),
                assigned_minutes=eff_mins,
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
        for a in after_working_asgs
    ]

    proposed_reqs: List[ProposedReplacementOffRequirement] = []
    for ob in all_run_obs:
        if int(ob.obligation_id) == int(target_ob.obligation_id):
            proposed_reqs.append(
                _db_ob_to_proposed(
                    ob,
                    data.start_date,
                    override_status="RESOLVED",
                    override_selected_date=target_date,
                )
            )
        else:
            proposed_reqs.append(_db_ob_to_proposed(ob, data.start_date))

    prior_context = _build_prior_context_from_db_rows(data, notes, all_run_obs)

    proposed_solve_result = RosterSolveResult(
        mode=run.mode,
        status=run.solver_status or run.status,
        has_solution=True,
        solver_feasible=bool(notes.get("solver_feasible", True)),
        solver_optimal=bool(notes.get("solver_optimal", run.solver_status == "OPTIMAL")),
        is_publishable=False,
        objective_value=float(run.objective_value) if run.objective_value is not None else None,
        runtime_seconds=float(run.solver_time_seconds or 0.0),
        stage_results=stage_objs,
        statistics=stats_obj,
        day_schedules=extracted_schedules,
        assignments=extracted_assignments,
        coverage_shortages=extracted_shortages if run.mode == "DIAGNOSTIC" else [],
        replacement_off_requirements=proposed_reqs,
    )

    is_v2_run = str(notes.get("solver_engine") or "v1") == "v2"
    if is_v2_run:
        from app.solver_v2.lifecycle import validate_v2_candidate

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
            replacement_off_requirements=proposed_reqs,
            prior_context=prior_context,
        )
        proposed_solve_result = v2_solve_res  # type: ignore[assignment]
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
            blocking_violations = [
                _make_violation(
                    i.code,
                    i.message,
                    category=i.category,
                    severity=i.severity,
                    employee_id=i.employee_id,
                    conflict_date=i.conflict_date,
                    brand_id=i.brand_id,
                    process_id=i.process_id,
                    shift_id=i.shift_id,
                    details=i.details,
                )
                for i in validation_result.blocking_errors
            ]
    else:
        for i in validation_result.blocking_errors:
            if i.code not in {"COVERAGE_UNDERSTAFFED", "COVERAGE_SHORTAGE_HEADCOUNT"}:
                blocking_violations.append(
                    _make_violation(
                        i.code,
                        i.message,
                        category=i.category,
                        severity=i.severity,
                        employee_id=i.employee_id,
                        conflict_date=i.conflict_date,
                        brand_id=i.brand_id,
                        process_id=i.process_id,
                        shift_id=i.shift_id,
                        details=i.details,
                    )
                )
            elif i.brand_id and i.process_id and i.conflict_date:
                bp_key = (i.brand_id, i.process_id, i.conflict_date)
                if after_shortages.get(bp_key, 0) > before_shortages.get(bp_key, 0):
                    blocking_violations.append(
                        _make_violation(
                            i.code,
                            i.message,
                            category=i.category,
                            severity=i.severity,
                            employee_id=i.employee_id,
                            conflict_date=i.conflict_date,
                            brand_id=i.brand_id,
                            process_id=i.process_id,
                            shift_id=i.shift_id,
                            details=i.details,
                        )
                    )

    return blocking_violations, impact_rows, validation_result, proposed_solve_result, removed_db_asgs


def _evaluate_candidate_dates_for_obligation(
    *,
    run: RosterRun,
    notes: Dict[str, Any],
    data: SchedulingInputData,
    employee_qualifications: Dict[str, Set[str]],
    model_config: ModelConfig,
    sched_rows: List[RosterDaySchedule],
    asg_rows: List[RosterAssignment],
    all_run_obs: List[RosterReplacementOffObligation],
    stage_objs: List[StageExecutionResult],
    stats_obj: SolverStatistics,
    ob: RosterReplacementOffObligation,
    include_candidate_evaluations: bool = True,
) -> Tuple[List[date], List[ReplacementOffCandidateCheckResponse], List[str], bool]:
    """Evaluate candidate dates for a pending obligation against all hard scheduling rules."""
    warnings: List[str] = []

    if ob.status == "RESOLVED":
        return [], [], [], False

    if int(ob.roster_run_id) != int(run.roster_run_id):
        warnings.append(
            f"Obligation was carried forward to roster run {ob.roster_run_id}; "
            f"replacement date selection must be performed on run {ob.roster_run_id}."
        )
        return [], [], warnings, ob.requires_carry_forward_review

    if run.status not in {"OPTIMAL", "FEASIBLE"} or not sched_rows:
        warnings.append(
            f"Roster run {run.roster_run_id} has status '{run.status}' without editable schedules."
        )
        return [], [], warnings, True

    eligible_dates: List[date] = []
    evaluations: List[ReplacementOffCandidateCheckResponse] = []

    for d in data.dates:
        if d < ob.holiday_date:
            continue
        violations, impact_rows, _, _, _ = _simulate_replacement_selection(
            run=run,
            notes=notes,
            data=data,
            employee_qualifications=employee_qualifications,
            model_config=model_config,
            sched_rows=sched_rows,
            asg_rows=asg_rows,
            all_run_obs=all_run_obs,
            stage_objs=stage_objs,
            stats_obj=stats_obj,
            target_ob=ob,
            target_date=d,
        )
        is_ok = (len(violations) == 0)
        if is_ok:
            eligible_dates.append(d)
        if include_candidate_evaluations:
            evaluations.append(
                ReplacementOffCandidateCheckResponse(
                    candidate_date=d,
                    eligible=is_ok,
                    blocking_reasons=[str(v.get("message") or v.get("code")) for v in violations],
                    coverage_impact=impact_rows,
                )
            )

    requires_review = (len(eligible_dates) == 0)
    if requires_review:
        warnings.append(
            f"No eligible replacement weekly-off date exists in {data.year}-{data.month:02d} "
            "without violating coverage, leave, holiday, or weekly-off constraints; carry forward to next month."
        )

    return eligible_dates, evaluations, warnings, requires_review


def _build_obligation_response(
    *,
    ob: RosterReplacementOffObligation,
    eligible_dates: List[date],
    evaluations: List[ReplacementOffCandidateCheckResponse],
    warnings: List[str],
    requires_review: bool,
) -> ReplacementOffItemResponse:
    emp = ob.employee
    return ReplacementOffItemResponse(
        obligation_id=int(ob.obligation_id),
        origin_roster_run_id=int(ob.origin_roster_run_id),
        roster_run_id=int(ob.roster_run_id),
        employee_id=ob.employee_id,
        employee_code=emp.employee_code if emp else ob.employee_id,
        full_name=emp.full_name if emp else ob.employee_id,
        holiday_date=ob.holiday_date,
        original_fixed_weekly_off_date=ob.holiday_date,
        holiday_id=ob.holiday_id,
        holiday_name=ob.holiday_name,
        status=ob.status,
        auto_approved_comp_off=False,
        is_carried_over=ob.is_carried_over,
        eligible_candidate_dates=eligible_dates,
        requires_carry_forward_review=requires_review if ob.status == "PENDING_MANAGER_SELECTION" else False,
        reason=ob.source_reason,
        validation_checks_required=["COVERAGE", "EMPLOYEE_CAPACITY", "WEEKLY_OFF_RULES", "AVAILABILITY"],
        selected_replacement_date=ob.selected_replacement_date,
        resolved_by_user_id=ob.resolved_by_user_id,
        resolved_by_employee_id=ob.resolved_by_employee_id,
        resolver_snapshot=ob.resolver_snapshot,
        resolved_at=ob.resolved_at,
        resolution_notes=ob.resolution_notes,
        validation_warnings=warnings,
        created_at=ob.created_at,
        candidate_evaluations=evaluations,
    )


# =============================================================================
# PUBLIC STEP 10C SERVICE ENTRY POINTS
# =============================================================================

def list_run_replacement_offs(
    db: Session,
    roster_run_id: int,
    *,
    status_filter: Optional[str] = None,
    employee_id: Optional[str] = None,
) -> ReplacementOffListResponse:
    """List authoritative replacement weekly-off obligations for a run with live candidate dates."""
    run = db.get(RosterRun, roster_run_id)
    if run is None:
        raise ReplacementOffNotFoundError(f"Roster run {roster_run_id} was not found.")

    (
        notes,
        _,
        data,
        employee_qualifications,
        model_config,
        sched_rows,
        asg_rows,
        all_run_obs,
        stage_objs,
        stats_obj,
    ) = _load_run_state_for_replacement_check(db, run)

    pending_cnt = sum(1 for ob in all_run_obs if ob.status == "PENDING_MANAGER_SELECTION")
    resolved_cnt = sum(1 for ob in all_run_obs if ob.status == "RESOLVED")

    filtered = all_run_obs
    if status_filter is not None:
        filtered = [ob for ob in filtered if ob.status == status_filter]
    if employee_id is not None:
        filtered = [ob for ob in filtered if ob.employee_id == employee_id]

    items: List[ReplacementOffItemResponse] = []
    for ob in filtered:
        elig_dates, evals, warns, req_rev = _evaluate_candidate_dates_for_obligation(
            run=run,
            notes=notes,
            data=data,
            employee_qualifications=employee_qualifications,
            model_config=model_config,
            sched_rows=sched_rows,
            asg_rows=asg_rows,
            all_run_obs=all_run_obs,
            stage_objs=stage_objs,
            stats_obj=stats_obj,
            ob=ob,
            include_candidate_evaluations=True,
        )
        items.append(
            _build_obligation_response(
                ob=ob,
                eligible_dates=elig_dates,
                evaluations=evals,
                warnings=warns,
                requires_review=req_rev,
            )
        )

    return ReplacementOffListResponse(
        roster_run_id=int(run.roster_run_id),
        year=run.roster_month.year,
        month=run.roster_month.month,
        total_count=len(items),
        pending_count=pending_cnt,
        resolved_count=resolved_cnt,
        items=items,
    )


def get_replacement_off_detail(
    db: Session,
    roster_run_id: int,
    obligation_id: int,
) -> ReplacementOffItemResponse:
    """Return single replacement-off obligation detail and live candidate feasibility."""
    run = db.get(RosterRun, roster_run_id)
    if run is None:
        raise ReplacementOffNotFoundError(f"Roster run {roster_run_id} was not found.")

    (
        notes,
        _,
        data,
        employee_qualifications,
        model_config,
        sched_rows,
        asg_rows,
        all_run_obs,
        stage_objs,
        stats_obj,
    ) = _load_run_state_for_replacement_check(db, run)

    target_ob = next((ob for ob in all_run_obs if int(ob.obligation_id) == obligation_id), None)
    if target_ob is None:
        raise ReplacementOffNotFoundError(
            f"Replacement-off obligation {obligation_id} was not found for roster run {roster_run_id}."
        )

    elig_dates, evals, warns, req_rev = _evaluate_candidate_dates_for_obligation(
        run=run,
        notes=notes,
        data=data,
        employee_qualifications=employee_qualifications,
        model_config=model_config,
        sched_rows=sched_rows,
        asg_rows=asg_rows,
        all_run_obs=all_run_obs,
        stage_objs=stage_objs,
        stats_obj=stats_obj,
        ob=target_ob,
        include_candidate_evaluations=True,
    )
    return _build_obligation_response(
        ob=target_ob,
        eligible_dates=elig_dates,
        evaluations=evals,
        warnings=warns,
        requires_review=req_rev,
    )


def select_replacement_off_date(
    db: Session,
    roster_run_id: int,
    obligation_id: int,
    request: ReplacementOffSelectRequest,
    current_user: AppUser,
) -> ReplacementOffResolutionResponse:
    """Validate and atomically apply a manager's replacement weekly-off selection."""
    try:
        # Acquire pessimistic locks in fixed parent->child order (RosterRun -> Obligation)
        run = db.scalars(
            select(RosterRun)
            .filter(RosterRun.roster_run_id == roster_run_id)
            .with_for_update()
        ).first()
        if run is None:
            raise ReplacementOffNotFoundError(f"Roster run {roster_run_id} was not found.")

        ob = db.scalars(
            select(RosterReplacementOffObligation)
            .filter(RosterReplacementOffObligation.obligation_id == obligation_id)
            .with_for_update()
        ).first()
        if ob is None or (
            int(ob.roster_run_id) != roster_run_id and int(ob.origin_roster_run_id) != roster_run_id
        ):
            raise ReplacementOffNotFoundError(
                f"Replacement-off obligation {obligation_id} was not found for roster run {roster_run_id}."
            )

        if run.status in {"PUBLISHED", "SUPERSEDED"}:
            raise ReplacementOffConflictError(
                "ROSTER_ALREADY_PUBLISHED" if run.status == "PUBLISHED" else "ROSTER_SUPERSEDED",
                f"Roster run {roster_run_id} is {run.status} and immutable; create a new version instead.",
                roster_run_id,
                obligation_id,
            )

        if run.status not in {"OPTIMAL", "FEASIBLE"}:
            raise ReplacementOffConflictError(
                "RUN_NOT_EDITABLE_IN_STATUS",
                f"Roster run {roster_run_id} has status '{run.status}' and cannot resolve replacement offs.",
                roster_run_id,
                obligation_id,
            )

        if ob.status == "RESOLVED":
            raise ReplacementOffConflictError(
                "OBLIGATION_ALREADY_RESOLVED",
                (
                    f"Replacement-off obligation {obligation_id} is already RESOLVED on "
                    f"{ob.selected_replacement_date}."
                ),
                roster_run_id,
                obligation_id,
            )

        if int(ob.roster_run_id) != roster_run_id:
            raise ReplacementOffConflictError(
                "OBLIGATION_CARRIED_TO_NEWER_RUN",
                (
                    f"Obligation {obligation_id} was carried forward to active run {ob.roster_run_id}; "
                    f"select its replacement date on run {ob.roster_run_id}."
                ),
                roster_run_id,
                obligation_id,
            )

        (
            notes,
            region_code,
            data,
            employee_qualifications,
            model_config,
            sched_rows,
            asg_rows,
            all_run_obs,
            stage_objs,
            stats_obj,
        ) = _load_run_state_for_replacement_check(db, run)

        blocking_violations, impact_rows, validation_result, proposed_solve_result, removed_db_asgs = (
            _simulate_replacement_selection(
                run=run,
                notes=notes,
                data=data,
                employee_qualifications=employee_qualifications,
                model_config=model_config,
                sched_rows=sched_rows,
                asg_rows=asg_rows,
                all_run_obs=all_run_obs,
                stage_objs=stage_objs,
                stats_obj=stats_obj,
                target_ob=ob,
                target_date=request.selected_replacement_date,
            )
        )

        if blocking_violations:
            raise ReplacementOffValidationError(
                roster_run_id,
                obligation_id,
                code="REPLACEMENT_OFF_SELECTION_INVALID",
                message=(
                    f"Selected replacement date {request.selected_replacement_date} violates "
                    f"{len(blocking_violations)} scheduling constraint(s); no changes were persisted."
                ),
                violations=blocking_violations,
                coverage_impact=impact_rows,
            )

        assert validation_result is not None and proposed_solve_result is not None

        is_v2_run = str(notes.get("solver_engine") or "v1") == "v2"
        v2_extra_notes: Optional[Dict[str, Any]] = None
        if is_v2_run:
            from app.solver_v2.lifecycle import map_v2_candidate_result

            prior_context_map = _build_prior_context_from_db_rows(data, notes, all_run_obs)
            mapped, v2_extra_notes = map_v2_candidate_result(
                data=data,
                solve_result=proposed_solve_result,  # type: ignore[arg-type]
                validation_result=validation_result,
                prior_context=prior_context_map,
                coverage_shortages=[],
                notes=notes,
            )
        else:
            mapped = map_roster_result(
                data=data,
                solve_result=proposed_solve_result,
                validation_result=validation_result,
                pre_solver_result=None,
            )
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

        target_date = request.selected_replacement_date
        target_sched = next(
            s for s in sched_rows if s.employee_id == ob.employee_id and s.work_date == target_date
        )

        before_data = {
            "obligation_id": int(ob.obligation_id),
            "origin_roster_run_id": int(ob.origin_roster_run_id),
            "roster_run_id": int(ob.roster_run_id),
            "status": ob.status,
            "selected_replacement_date": ob.selected_replacement_date.isoformat() if ob.selected_replacement_date else None,
            "day_schedule": {
                "day_schedule_id": int(target_sched.day_schedule_id),
                "work_date": target_date.isoformat(),
                "status": target_sched.status,
                "shift_id": target_sched.shift_id,
                "assigned_hours": float(target_sched.assigned_hours or 0.0),
            },
            "removed_assignments": [
                {
                    "roster_assignment_id": int(a.roster_assignment_id),
                    "brand_id": a.brand_id,
                    "process_id": a.process_id,
                    "shift_id": a.shift_id,
                    "assignment_role": a.assignment_role,
                    "assigned_hours": float(a.assigned_hours or 0.0),
                }
                for a in removed_db_asgs
            ],
        }

        # 1. Remove only target date assignments for this employee on this run
        for d_row in removed_db_asgs:
            db.delete(d_row)
        db.flush()

        # 2. Update target date day schedule to WEEKLY_OFF
        target_sched.status = "WEEKLY_OFF"
        target_sched.shift_id = None
        target_sched.assigned_hours = Decimal("0.00")

        # 3. Update authoritative RosterReplacementOffObligation row
        actor_snapshot = f"{current_user.username} ({current_user.role})"[:100]
        clean_notes = (
            request.resolution_notes.strip()
            if request.resolution_notes and request.resolution_notes.strip()
            else None
        )
        now_utc = datetime.now(timezone.utc)

        ob.status = "RESOLVED"
        ob.selected_replacement_date = target_date
        ob.resolved_by_user_id = current_user.user_id
        ob.resolved_by_employee_id = current_user.employee_id
        ob.resolver_snapshot = actor_snapshot
        ob.resolved_at = now_utc
        ob.resolution_notes = clean_notes
        ob.requires_carry_forward_review = False

        # 4. Refresh RosterConflict rows for this run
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

        # 5. Refresh roster_runs.notes metadata cleanly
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
                "last_replacement_off_resolved_at": now_utc.isoformat(),
                "last_replacement_off_resolved_by": current_user.username,
            }
        )
        if v2_extra_notes:
            updated_notes.update(v2_extra_notes)
        updated_notes.pop("cold_start_acknowledgement", None)
        if notes.get("approval_status") in {"PENDING_APPROVAL", "APPROVED"}:
            updated_notes["approval_status"] = "INVALIDATED"
            updated_notes["approval_invalidated_at"] = now_utc.isoformat()
            pending_apprs = list(
                db.scalars(
                    select(RosterApproval).filter(
                        RosterApproval.roster_run_id == roster_run_id,
                        RosterApproval.decision == "PENDING",
                    )
                ).all()
            )
            for appr in pending_apprs:
                appr.decision = "REJECTED"
                appr.approver_user_id = current_user.user_id
                appr.approver_employee_id = current_user.employee_id
                appr.approver_snapshot = f"{current_user.username} ({current_user.role})"[:100]
                appr.decided_at = now_utc
                appr.comments = "Invalidated by replacement weekly-off resolution before publishing."
        run.notes = json.dumps(updated_notes, default=_json_default)
        run.published_at = None

        # 6. Insert structured audit entry into roster_change_logs
        after_data = {
            "obligation_id": int(ob.obligation_id),
            "origin_roster_run_id": int(ob.origin_roster_run_id),
            "roster_run_id": int(ob.roster_run_id),
            "employee_id": ob.employee_id,
            "holiday_date": ob.holiday_date.isoformat(),
            "status": "RESOLVED",
            "selected_replacement_date": target_date.isoformat(),
            "day_schedule": {
                "day_schedule_id": int(target_sched.day_schedule_id),
                "work_date": target_date.isoformat(),
                "status": "WEEKLY_OFF",
                "shift_id": None,
                "assigned_hours": 0.0,
            },
            "removed_assignments_count": len(removed_db_asgs),
            "validation_status": mapped.validation_status,
            "is_publishable": mapped.is_publishable,
        }
        change_log = RosterChangeLog(
            roster_run_id=roster_run_id,
            changed_by=current_user.employee_id,
            changed_by_user_id=current_user.user_id,
            changer_snapshot=actor_snapshot,
            change_type="MANUAL_EDIT",
            entity_type="REPLACEMENT_OFF_OBLIGATION",
            entity_id=str(ob.obligation_id)[:50],
            before_data=before_data,
            after_data=after_data,
            reason=clean_notes,
        )
        db.add(change_log)

        db.commit()
        db.refresh(ob)
        db.refresh(target_sched)
        db.refresh(change_log)
    except Exception:
        db.rollback()
        raise

    emp = ob.employee
    pod = emp.pod if emp is not None else None
    updated_sched_resp = PersistedDayScheduleResponse(
        day_schedule_id=int(target_sched.day_schedule_id),
        employee_id=target_sched.employee_id,
        employee_code=emp.employee_code if emp else target_sched.employee_id,
        full_name=emp.full_name if emp else target_sched.employee_id,
        pod_id=emp.pod_id if emp else None,
        pod_code=pod.pod_code if pod else None,
        pod_name=pod.pod_name if pod else None,
        work_date=target_sched.work_date,
        status=target_sched.status,
        shift_id=target_sched.shift_id,
        shift_code=None,
        shift_name=None,
        assigned_hours=0.0,
        assigned_minutes=0,
        shift_net_hours=0.0,
        shift_net_minutes=0,
        buffer_hours=0.0,
        buffer_minutes=0,
        absence_source_id=None,
        has_conflict=any(
            c.employee_id == ob.employee_id
            and c.conflict_date == target_date
            and c.conflict_category in {"HARD_CONSTRAINT_ERROR", "DIAGNOSTIC_SHORTAGE"}
            for c in mapped.conflicts
        ),
    )

    ob_resp = _build_obligation_response(
        ob=ob,
        eligible_dates=[],
        evaluations=[],
        warnings=[],
        requires_review=False,
    )
    return ReplacementOffResolutionResponse(
        obligation=ob_resp,
        roster_run_id=int(run.roster_run_id),
        origin_roster_run_id=int(ob.origin_roster_run_id),
        validation_status=mapped.validation_status,
        is_valid=mapped.is_valid,
        is_publishable=mapped.is_publishable,
        publishability_reason=mapped.publishability_reason,
        pending_replacement_offs_count=mapped.summary.pending_replacement_offs_count,
        coverage_impact=impact_rows,
        updated_day_schedule=updated_sched_resp,
        removed_assignments_count=len(removed_db_asgs),
        change_log=RosterChangeLogResponse.model_validate(change_log),
    )
