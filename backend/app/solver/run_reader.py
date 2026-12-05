"""Read-Only Persistence Retrieval Service for Module 3 Roster Runs (Step 10A).

Provides pagination-aware run listing (`list_roster_runs`) and complete persisted
roster reconstruction (`get_roster_run_detail`) scoped strictly by `roster_run_id`:
- Uses eager batch queries (`joinedload`) to avoid N+1 query patterns.
- Reads validation, publishability, weekly-off ledgers, and pending replacement-off
  requirements safely from `roster_runs.notes` JSON without crashing on missing or
  malformed notes.
- Reconstructs daily coverage (`MET`, `UNDERSTAFFED`, `OVERSTAFFED`, `CLOSED`)
  using saved `roster_assignments` and effective `process_working_rules` /
  `coverage_requirements` / `public_holidays`.
- Strictly read-only: never mutates PostgreSQL records, solver outcomes, or
  publishability gates (diagnostic and invalid runs always stay non-publishable).
"""

import calendar
from datetime import date
import json
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import extract, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.master import Brand, Employee, Process
from app.models.roster import (
    RosterAssignment,
    RosterConflict,
    RosterDaySchedule,
    RosterReplacementOffObligation,
    RosterRun,
)
from app.models.scheduling import CoverageRequirement, ProcessWorkingRule, PublicHoliday
from app.schemas.roster_schemas import (
    EmployeeWorkloadSummaryResponse,
    HistoricalContextStatusResponse,
    MappedCoverageResultResponse,
    MappedReplacementOffResponse,
    MappedResultSummaryResponse,
    PersistedConflictResponse,
    PersistedDayScheduleResponse,
    PersistedRosterAssignmentResponse,
    PersistedWeeklyOffLedgerResponse,
    RosterPreferenceOutcomeResponse,
    RosterRunDetailResponse,
    RosterRunListItemResponse,
    RosterRunListResponse,
    SolverStatisticsResponse,
    StageExecutionResponse,
)
from app.solver.data_loader import calculate_shift_durations


# =============================================================================
# SAFE NOTES & PUBLISHABILITY HELPERS
# =============================================================================

def _safe_parse_notes(raw_notes: Optional[str]) -> Tuple[Dict[str, Any], Optional[str]]:
    """Safely parse JSON metadata from `roster_runs.notes` without raising on bad JSON."""
    if raw_notes is None or not str(raw_notes).strip():
        return {}, "Run metadata notes are empty; validation and ledger details unavailable."
    try:
        parsed = json.loads(raw_notes)
    except Exception:
        return {}, "Run metadata notes contain malformed JSON; validation and ledger details defaulted safely."
    if not isinstance(parsed, dict):
        return {}, "Run metadata notes do not form a JSON object; defaulted safely."
    return parsed, None


def _merge_ack_into_historical_status(
    hist_dict: Dict[str, Any],
    notes: Dict[str, Any],
) -> Dict[str, Any]:
    """Overlay audited cold-start acknowledgement metadata without altering boundary verification flags."""
    merged = dict(hist_dict)
    ack = notes.get("cold_start_acknowledgement")
    if isinstance(ack, dict) and ack.get("acknowledged") is True:
        merged["cold_start_acknowledged"] = True
        merged["acknowledged_by"] = ack.get("acknowledged_by")
        merged["acknowledged_by_role"] = ack.get("acknowledged_by_role")
        merged["acknowledged_at"] = ack.get("acknowledged_at")
        merged["acknowledgement_reason"] = ack.get("acknowledgement_reason")
    else:
        merged.setdefault("cold_start_acknowledged", False)
    return merged


def _derive_validation_and_publishability(
    run: RosterRun,
    notes: Dict[str, Any],
) -> Tuple[str, bool, bool, bool, str]:
    """Safely derive validation status, validity, and publishability without trusting solver_status alone."""
    raw_indep = bool(notes.get("independent_validation_completed", False))
    raw_valid = bool(notes.get("is_valid", False))
    raw_pub = bool(notes.get("is_publishable", False))
    val_status = str(notes.get("validation_status") or ("NOT_VALIDATED" if not raw_indep else "FAILED"))
    if val_status not in {"PASSED", "PASSED_WITH_WARNINGS", "FAILED", "NOT_VALIDATED"}:
        val_status = "NOT_VALIDATED"

    # Never report failed/infeasible runs as valid, and never trust publishability without completed STRICT validation
    is_valid = raw_valid and raw_indep and run.status not in {"INFEASIBLE", "FAILED"}
    is_v2 = str(notes.get("solver_engine") or "v1") == "v2"
    hc = notes.get("historical_context_status") if isinstance(notes.get("historical_context_status"), dict) else {}
    hist_state = str(hc.get("historical_status") or "COMPLETE")
    ack = notes.get("cold_start_acknowledgement") if isinstance(notes.get("cold_start_acknowledgement"), dict) else {}
    cold_start_ack_ok = bool(ack.get("acknowledged") is True)

    if run.mode == "DIAGNOSTIC":
        is_publishable = False
        reason = str(notes.get("publishability_reason") or "Diagnostic rosters are never publishable.")
    elif not raw_indep:
        is_publishable = False
        reason = str(
            notes.get("publishability_reason")
            or "Independent roster validation metadata missing; roster cannot be published."
        )
    elif not is_valid or run.status not in {"OPTIMAL", "FEASIBLE", "PUBLISHED"}:
        is_publishable = False
        reason = str(
            notes.get("publishability_reason")
            or f"Roster status '{run.status}' / validation '{val_status}' is not eligible for publishing."
        )
    elif is_v2 and hist_state == "PARTIAL_MISSING":
        is_publishable = False
        reason = str(
            notes.get("publishability_reason")
            or "Previous-month history is partially missing for active employees; publishing is blocked."
        )
    elif is_v2 and hist_state == "COLD_START_MISSING":
        if cold_start_ack_ok:
            is_publishable = True
            reason = (
                "Current-month STRICT V2 validation passed with warnings; cold-start missing prior-month "
                "history explicitly acknowledged (boundary checks remain unverified)."
            )
        else:
            is_publishable = False
            reason = str(
                notes.get("publishability_reason")
                or "Cold-start previous-month history missing; explicit ADMIN or OPERATIONS_MANAGER acknowledgement required before publishing."
            )
    elif not raw_pub:
        is_publishable = False
        reason = str(
            notes.get("publishability_reason")
            or f"Roster status '{run.status}' / validation '{val_status}' is not eligible for publishing."
        )
    else:
        is_publishable = True
        reason = str(
            notes.get("publishability_reason")
            or "Independent validation passed for STRICT roster; eligible for publishing."
        )

    return val_status, raw_indep, is_valid, is_publishable, reason


def _classify_persisted_conflict(c: RosterConflict) -> str:
    """Classify a `RosterConflict` row consistently with Step 7 conflict categories."""
    if c.conflict_code == "COVERAGE_SHORTAGE_HEADCOUNT":
        return "DIAGNOSTIC_SHORTAGE"
    if c.conflict_code.startswith("PREFERENCE_"):
        return "PREFERENCE"
    if c.severity in {"ERROR", "CRITICAL"}:
        return "HARD_CONSTRAINT_ERROR"
    return "WARNING"


# =============================================================================
# STEP 10A.1: ROSTER RUN LISTING
# =============================================================================

def list_roster_runs(
    db: Session,
    year: Optional[int] = None,
    month: Optional[int] = None,
    mode: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> RosterRunListResponse:
    """List persisted roster runs (newest first) without loading child schedules or assignments."""
    query = db.query(RosterRun)
    if year is not None:
        query = query.filter(extract("year", RosterRun.roster_month) == year)
    if month is not None:
        query = query.filter(extract("month", RosterRun.roster_month) == month)
    if mode is not None:
        query = query.filter(RosterRun.mode == mode)
    if status is not None:
        query = query.filter(RosterRun.status == status)

    total = query.count()
    total_pages = math.ceil(total / page_size) if total > 0 else 0

    rows = (
        query.order_by(RosterRun.created_at.desc(), RosterRun.roster_run_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    run_ids = [int(r.roster_run_id) for r in rows]
    pending_counts_by_run: Dict[int, int] = {}
    runs_with_db_obligations: Set[int] = set()
    if run_ids:
        ob_summary_rows = db.execute(
            select(
                RosterReplacementOffObligation.origin_roster_run_id,
                RosterReplacementOffObligation.roster_run_id,
                RosterReplacementOffObligation.status,
            ).filter(
                or_(
                    RosterReplacementOffObligation.roster_run_id.in_(run_ids),
                    RosterReplacementOffObligation.origin_roster_run_id.in_(run_ids),
                )
            )
        ).all()
        for orig_rid, curr_rid, ob_status in ob_summary_rows:
            for rid_val in {int(orig_rid), int(curr_rid)}:
                if rid_val in run_ids:
                    runs_with_db_obligations.add(rid_val)
                    if ob_status == "PENDING_MANAGER_SELECTION":
                        pending_counts_by_run[rid_val] = pending_counts_by_run.get(rid_val, 0) + 1

    items: List[RosterRunListItemResponse] = []
    for run in rows:
        notes, meta_warn = _safe_parse_notes(run.notes)
        val_status, indep_done, is_valid, is_publishable, reason = _derive_validation_and_publishability(
            run, notes
        )
        summary_dict = notes.get("summary") if isinstance(notes.get("summary"), dict) else {}
        rep_list = (
            notes.get("replacement_off_requirements")
            if isinstance(notes.get("replacement_off_requirements"), list)
            else []
        )
        rid_int = int(run.roster_run_id)
        if rid_int in runs_with_db_obligations:
            pending_count_val = pending_counts_by_run.get(rid_int, 0)
        else:
            pending_count_val = int(
                summary_dict.get(
                    "pending_replacement_offs_count",
                    sum(
                        1
                        for r in rep_list
                        if isinstance(r, dict) and r.get("status", "PENDING_MANAGER_SELECTION") == "PENDING_MANAGER_SELECTION"
                    ),
                )
                or 0
            )

        items.append(
            RosterRunListItemResponse(
                roster_run_id=rid_int,
                roster_name=run.roster_name,
                solver_engine=str(notes.get("solver_engine") or "v1"),
                roster_month=run.roster_month,
                year=run.roster_month.year,
                month=run.roster_month.month,
                mode=run.mode,
                status=run.status,
                solver_status=run.solver_status,
                objective_value=float(run.objective_value) if run.objective_value is not None else None,
                solver_time_seconds=float(run.solver_time_seconds) if run.solver_time_seconds is not None else None,
                created_by=run.created_by,
                created_by_user_id=run.created_by_user_id,
                created_at=run.created_at,
                published_at=run.published_at,
                region_code=str(notes.get("region_code") or "IN-MH"),
                validation_status=val_status,
                independent_validation_completed=indep_done,
                is_valid=is_valid,
                is_publishable=is_publishable,
                publishability_reason=reason,
                total_day_schedules=int(summary_dict.get("total_day_schedules", 0) or 0),
                total_assignments=int(summary_dict.get("total_assignments", 0) or 0),
                total_conflicts=int(summary_dict.get("total_conflicts", 0) or 0),
                total_shortage_headcount=int(summary_dict.get("total_shortage_headcount", 0) or 0),
                pending_replacement_offs_count=pending_count_val,
                metadata_warning=meta_warn,
            )
        )

    return RosterRunListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


# =============================================================================
# STEP 10A.2: ROSTER RUN DETAIL RETRIEVAL
# =============================================================================

def _reconstruct_coverage_results(
    db: Session,
    year: int,
    month: int,
    region_code: str,
    dates: List[date],
    assignments: List[PersistedRosterAssignmentResponse],
) -> List[MappedCoverageResultResponse]:
    """Reconstruct daily coverage status using saved assignments and effective working/coverage rules."""
    start_date = dates[0]
    end_date = dates[-1]

    brands = {b.brand_id: b for b in db.scalars(select(Brand)).all()}
    processes = {p.process_id: p for p in db.scalars(select(Process)).all()}
    holidays: Set[date] = {
        h.holiday_date
        for h in db.scalars(
            select(PublicHoliday).filter(
                PublicHoliday.is_active == True,
                PublicHoliday.region_code == region_code,
                PublicHoliday.holiday_date >= start_date,
                PublicHoliday.holiday_date <= end_date,
            )
        ).all()
    }
    rules_by_bp: Dict[Tuple[str, str], List[ProcessWorkingRule]] = {}
    for r in db.scalars(
        select(ProcessWorkingRule).filter(
            ProcessWorkingRule.is_active == True,
            ProcessWorkingRule.effective_from <= end_date,
            or_(
                ProcessWorkingRule.effective_to.is_(None),
                ProcessWorkingRule.effective_to >= start_date,
            ),
        )
    ).all():
        rules_by_bp.setdefault((r.brand_id, r.process_id), []).append(r)

    cov_by_bp: Dict[Tuple[str, str], List[CoverageRequirement]] = {}
    for c in db.scalars(
        select(CoverageRequirement).filter(
            CoverageRequirement.is_active == True,
            CoverageRequirement.effective_from <= end_date,
            or_(
                CoverageRequirement.effective_to.is_(None),
                CoverageRequirement.effective_to >= start_date,
            ),
        )
    ).all():
        cov_by_bp.setdefault((c.brand_id, c.process_id), []).append(c)

    assigned_by_slot: Dict[Tuple[str, str, date], Set[str]] = {}
    for a in assignments:
        assigned_by_slot.setdefault((a.brand_id, a.process_id, a.work_date), set()).add(a.employee_id)

    all_bps = sorted(
        set(rules_by_bp.keys())
        | set(cov_by_bp.keys())
        | {(a.brand_id, a.process_id) for a in assignments}
    )
    weekday_attrs = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    coverage_results: List[MappedCoverageResultResponse] = []

    for d in dates:
        wd_attr = weekday_attrs[d.weekday()]
        is_holiday = d in holidays
        for brand_id, process_id in all_bps:
            br = brands.get(brand_id)
            pr = processes.get(process_id)
            rule = next(
                (
                    r
                    for r in rules_by_bp.get((brand_id, process_id), [])
                    if r.effective_from <= d and (r.effective_to is None or r.effective_to >= d)
                ),
                None,
            )
            cov = next(
                (
                    c
                    for c in cov_by_bp.get((brand_id, process_id), [])
                    if c.effective_from <= d and (c.effective_to is None or c.effective_to >= d)
                ),
                None,
            )

            is_operating = False
            if (
                br is not None
                and br.active
                and pr is not None
                and pr.active
                and rule is not None
                and bool(getattr(rule, wd_attr, False))
            ):
                is_operating = (rule.public_holiday_policy == "WORK") if is_holiday else True

            emp_ids = sorted(assigned_by_slot.get((brand_id, process_id, d), set()))
            assigned_count = len(emp_ids)

            if not is_operating:
                coverage_results.append(
                    MappedCoverageResultResponse(
                        brand_id=brand_id,
                        brand_code=br.brand_code if br else brand_id,
                        brand_name=br.brand_name if br else brand_id,
                        process_id=process_id,
                        process_code=pr.process_code if pr else process_id,
                        process_name=pr.process_name if pr else process_id,
                        work_date=d,
                        is_operating=False,
                        minimum_staff=0,
                        maximum_staff=None,
                        assigned_staff=assigned_count,
                        assigned_employee_ids=emp_ids,
                        required_hours_per_employee=0.0,
                        shortage_headcount=0,
                        overstaffed_headcount=assigned_count,
                        coverage_status="OVERSTAFFED" if assigned_count > 0 else "CLOSED",
                    )
                )
                continue

            min_staff = int(cov.minimum_staff) if cov is not None else 0
            max_staff = int(cov.maximum_staff) if (cov is not None and cov.maximum_staff is not None) else None
            req_hours = float(cov.required_hours_per_employee) if cov is not None else 0.0
            shortage = max(0, min_staff - assigned_count)
            over = max(0, assigned_count - max_staff) if max_staff is not None else 0
            cov_status = "UNDERSTAFFED" if shortage > 0 else ("OVERSTAFFED" if over > 0 else "MET")

            coverage_results.append(
                MappedCoverageResultResponse(
                    brand_id=brand_id,
                    brand_code=br.brand_code if br else brand_id,
                    brand_name=br.brand_name if br else brand_id,
                    process_id=process_id,
                    process_code=pr.process_code if pr else process_id,
                    process_name=pr.process_name if pr else process_id,
                    work_date=d,
                    is_operating=True,
                    minimum_staff=min_staff,
                    maximum_staff=max_staff,
                    assigned_staff=assigned_count,
                    assigned_employee_ids=emp_ids,
                    required_hours_per_employee=req_hours,
                    shortage_headcount=shortage,
                    overstaffed_headcount=over,
                    coverage_status=cov_status,
                )
            )

    return coverage_results


def get_roster_run_detail(db: Session, roster_run_id: int) -> Optional[RosterRunDetailResponse]:
    """Load complete persisted roster run details scoped strictly to `roster_run_id`."""
    run = db.get(RosterRun, roster_run_id)
    if run is None:
        return None

    year = run.roster_month.year
    month = run.roster_month.month
    _, last_day = calendar.monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)
    dates = [date(year, month, day) for day in range(1, last_day + 1)]

    notes, meta_warn = _safe_parse_notes(run.notes)
    region_code = str(notes.get("region_code") or "IN-MH")
    val_status, indep_done, is_valid, is_publishable, reason = _derive_validation_and_publishability(
        run, notes
    )

    # Batch query schedules, assignments, conflicts strictly scoped by roster_run_id (zero N+1)
    sched_rows = db.scalars(
        select(RosterDaySchedule)
        .options(
            joinedload(RosterDaySchedule.employee).joinedload(Employee.pod),
            joinedload(RosterDaySchedule.shift),
        )
        .filter(RosterDaySchedule.roster_run_id == roster_run_id)
        .order_by(RosterDaySchedule.employee_id, RosterDaySchedule.work_date)
    ).all()

    asg_rows = db.scalars(
        select(RosterAssignment)
        .options(
            joinedload(RosterAssignment.employee).joinedload(Employee.pod),
            joinedload(RosterAssignment.brand),
            joinedload(RosterAssignment.process),
            joinedload(RosterAssignment.shift),
        )
        .filter(RosterAssignment.roster_run_id == roster_run_id)
        .order_by(
            RosterAssignment.work_date,
            RosterAssignment.employee_id,
            RosterAssignment.brand_id,
            RosterAssignment.process_id,
        )
    ).all()

    conf_rows = db.scalars(
        select(RosterConflict)
        .filter(RosterConflict.roster_run_id == roster_run_id)
        .order_by(RosterConflict.conflict_date.asc().nullsfirst(), RosterConflict.conflict_id.asc())
    ).all()

    # Map conflicts & flag affected (employee_id, work_date) cells
    mapped_conflicts: List[PersistedConflictResponse] = []
    flagged_emp_dates: Set[Tuple[str, date]] = set()
    for c in conf_rows:
        cat = _classify_persisted_conflict(c)
        if c.employee_id is not None and c.conflict_date is not None and cat in {
            "HARD_CONSTRAINT_ERROR",
            "DIAGNOSTIC_SHORTAGE",
        }:
            flagged_emp_dates.add((c.employee_id, c.conflict_date))
        mapped_conflicts.append(
            PersistedConflictResponse(
                conflict_id=int(c.conflict_id),
                conflict_code=c.conflict_code,
                conflict_category=cat,
                severity=c.severity,
                message=c.message,
                resolution_status=c.resolution_status,
                employee_id=c.employee_id,
                conflict_date=c.conflict_date,
                brand_id=c.brand_id,
                process_id=c.process_id,
                shift_id=getattr(c, "shift_id", None),
                required_value=float(c.required_value) if c.required_value is not None else None,
                actual_value=float(c.actual_value) if c.actual_value is not None else None,
                created_at=c.created_at,
            )
        )

    hard_errors = [c for c in mapped_conflicts if c.conflict_category == "HARD_CONSTRAINT_ERROR"]
    diag_shortages = [c for c in mapped_conflicts if c.conflict_category == "DIAGNOSTIC_SHORTAGE"]
    warn_list = [c for c in mapped_conflicts if c.conflict_category == "WARNING"]
    pref_conflicts = [c for c in mapped_conflicts if c.conflict_category == "PREFERENCE"]

    # Map daily schedules & compute shift net/buffer hours from Shift templates
    shift_net_cache: Dict[str, Tuple[int, float]] = {}
    mapped_schedules: List[PersistedDayScheduleResponse] = []
    for ds in sched_rows:
        emp = ds.employee
        pod = emp.pod if emp is not None else None
        sh = ds.shift
        assigned_hours = float(ds.assigned_hours or 0.0)
        assigned_mins = int(round(assigned_hours * 60))

        net_mins, net_hours = 0, 0.0
        if sh is not None:
            if sh.shift_id not in shift_net_cache:
                _, nm, nh = calculate_shift_durations(sh.start_time, sh.end_time, sh.break_minutes)
                shift_net_cache[sh.shift_id] = (nm, nh)
            net_mins, net_hours = shift_net_cache[sh.shift_id]

        buffer_mins = max(0, net_mins - assigned_mins) if sh is not None else 0
        buffer_hours = round(buffer_mins / 60.0, 2) if sh is not None else 0.0

        mapped_schedules.append(
            PersistedDayScheduleResponse(
                day_schedule_id=int(ds.day_schedule_id),
                employee_id=ds.employee_id,
                employee_code=emp.employee_code if emp else ds.employee_id,
                full_name=emp.full_name if emp else ds.employee_id,
                pod_id=emp.pod_id if emp else None,
                pod_code=pod.pod_code if pod else None,
                pod_name=pod.pod_name if pod else None,
                work_date=ds.work_date,
                status=ds.status,
                shift_id=ds.shift_id,
                shift_code=sh.shift_code if sh else None,
                shift_name=sh.shift_name if sh else None,
                assigned_hours=assigned_hours,
                assigned_minutes=assigned_mins,
                shift_net_hours=net_hours,
                shift_net_minutes=net_mins,
                buffer_hours=buffer_hours,
                buffer_minutes=buffer_mins,
                has_conflict=(ds.employee_id, ds.work_date) in flagged_emp_dates,
            )
        )

    # Map assignments strictly from persisted historical `assignment_role` snapshots
    mapped_assignments: List[PersistedRosterAssignmentResponse] = []
    missing_role_count = 0
    invalid_role_count = 0
    for a in asg_rows:
        emp = a.employee
        pod = emp.pod if emp is not None else None
        br = a.brand
        pr = a.process
        sh = a.shift
        assigned_hours = float(a.assigned_hours or 0.0)
        assigned_mins = int(round(assigned_hours * 60))

        saved_role = a.assignment_role
        if saved_role in {"PRIMARY", "BACKUP", "TEMPORARY"}:
            is_backup = (saved_role == "BACKUP")
            role_label = saved_role
            role_source = "SNAPSHOT"
        elif saved_role is None:
            missing_role_count += 1
            is_backup = False
            role_label = "UNKNOWN"
            role_source = "LEGACY_UNRECORDED"
        else:
            invalid_role_count += 1
            is_backup = False
            role_label = "UNKNOWN"
            role_source = "INVALID_SNAPSHOT"

        mapped_assignments.append(
            PersistedRosterAssignmentResponse(
                roster_assignment_id=int(a.roster_assignment_id),
                employee_id=a.employee_id,
                employee_code=emp.employee_code if emp else a.employee_id,
                full_name=emp.full_name if emp else a.employee_id,
                pod_id=emp.pod_id if emp else None,
                pod_code=pod.pod_code if pod else None,
                pod_name=pod.pod_name if pod else None,
                work_date=a.work_date,
                brand_id=a.brand_id,
                brand_code=br.brand_code if br else a.brand_id,
                brand_name=br.brand_name if br else a.brand_id,
                process_id=a.process_id,
                process_code=pr.process_code if pr else a.process_id,
                process_name=pr.process_name if pr else a.process_id,
                shift_id=a.shift_id or "",
                shift_code=sh.shift_code if sh else None,
                shift_name=sh.shift_name if sh else None,
                assignment_status=a.assignment_status,
                assigned_hours=assigned_hours,
                assigned_minutes=assigned_mins,
                is_backup=is_backup,
                role_label=role_label,
                assignment_role=saved_role,
                role_source=role_source,
                is_manual_override=bool(a.is_manual_override),
            )
        )

    unverified_role_count = missing_role_count + invalid_role_count
    if unverified_role_count > 0:
        role_warn_msg = (
            f"{unverified_role_count} legacy/unverified assignment record(s) lack a valid persisted "
            "assignment_role snapshot (PRIMARY/BACKUP/TEMPORARY); historical role reported as UNKNOWN and not assumed PRIMARY."
        )
        meta_warn = f"{meta_warn} {role_warn_msg}".strip() if meta_warn else role_warn_msg
        is_valid = False
        is_publishable = False
        val_status = "FAILED"
        reason = role_warn_msg

    # Reconstruct coverage results ONLY when a generated solution exists
    has_solution = len(mapped_schedules) > 0 or len(mapped_assignments) > 0
    coverage_results = (
        _reconstruct_coverage_results(db, year, month, region_code, dates, mapped_assignments)
        if has_solution
        else []
    )

    # Reconstruct employee workload summaries from saved schedules + assignments
    workloads: Dict[str, EmployeeWorkloadSummaryResponse] = {}
    for ds in mapped_schedules:
        w = workloads.get(ds.employee_id)
        if w is None:
            w = EmployeeWorkloadSummaryResponse(
                employee_id=ds.employee_id,
                employee_code=ds.employee_code,
                full_name=ds.full_name,
                pod_id=ds.pod_id,
                work_days=0,
                weekly_off_days=0,
                holiday_days=0,
                leave_days=0,
                comp_off_days=0,
                unavailable_days=0,
                unscheduled_days=0,
                total_shift_net_hours=0.0,
                total_allocated_workload_hours=0.0,
                total_buffer_hours=0.0,
                total_process_allocations=0,
                backup_allocation_count=0,
                shift_counts={},
                preferences_evaluated=0,
                preferences_satisfied=0,
                preferences_unmet=0,
            )
            workloads[ds.employee_id] = w

        if ds.status == "WORK":
            w.work_days += 1
            if ds.shift_id:
                w.shift_counts[ds.shift_id] = w.shift_counts.get(ds.shift_id, 0) + 1
            w.total_shift_net_hours = round(w.total_shift_net_hours + ds.shift_net_hours, 2)
            w.total_allocated_workload_hours = round(w.total_allocated_workload_hours + ds.assigned_hours, 2)
            w.total_buffer_hours = round(w.total_buffer_hours + ds.buffer_hours, 2)
        elif ds.status == "WEEKLY_OFF":
            w.weekly_off_days += 1
        elif ds.status == "HOLIDAY":
            w.holiday_days += 1
        elif ds.status == "LEAVE":
            w.leave_days += 1
        elif ds.status == "COMP_OFF":
            w.comp_off_days += 1
        elif ds.status == "UNAVAILABLE":
            w.unavailable_days += 1
        elif ds.status == "UNSCHEDULED":
            w.unscheduled_days += 1

    for a in mapped_assignments:
        w = workloads.get(a.employee_id)
        if w is not None:
            w.total_process_allocations += 1
            if a.is_backup:
                w.backup_allocation_count += 1

    # Safely parse optional V2 preference outcomes and historical context status from notes
    sched_status_by_ed = {(ds.employee_id, ds.work_date): ds for ds in mapped_schedules}
    pref_outcomes_list: List[RosterPreferenceOutcomeResponse] = []
    if isinstance(notes.get("v2_preference_outcomes"), list):
        for item in notes["v2_preference_outcomes"]:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("preference_id") or "")
            emp_id = str(item.get("employee_id") or "")
            wd_raw = item.get("weekday")
            wd_val = int(wd_raw) if wd_raw is not None else None
            wt_val = int(item.get("weight", 1) or 1)
            unsat_reasons = item.get("unsatisfied_reasons") if isinstance(item.get("unsatisfied_reasons"), dict) else {}

            sat_dates_raw = item.get("satisfied_dates") if isinstance(item.get("satisfied_dates"), list) else []
            miss_dates_raw = item.get("missed_dates") if isinstance(item.get("missed_dates"), list) else []
            for d_str in sat_dates_raw:
                try:
                    td = date.fromisoformat(str(d_str))
                except Exception:
                    continue
                ds_obj = sched_status_by_ed.get((emp_id, td))
                st_str = ds_obj.status if ds_obj else "WEEKLY_OFF"
                pref_outcomes_list.append(
                    RosterPreferenceOutcomeResponse(
                        preference_id=pid,
                        employee_id=emp_id,
                        preference_type="PREFERRED_OFF",
                        target_date=td,
                        weekday=wd_val,
                        weight=wt_val,
                        satisfied=True,
                        actual_status=st_str,
                        actual_shift_id=ds_obj.shift_id if ds_obj else None,
                        message=f"Employee {emp_id} preferred off on {td} honored ({st_str}).",
                        unsatisfied_reason=None,
                    )
                )
            for d_str in miss_dates_raw:
                try:
                    td = date.fromisoformat(str(d_str))
                except Exception:
                    continue
                ds_obj = sched_status_by_ed.get((emp_id, td))
                st_str = ds_obj.status if ds_obj else None
                reason_str = str(unsat_reasons.get(str(d_str)) or "")
                pref_outcomes_list.append(
                    RosterPreferenceOutcomeResponse(
                        preference_id=pid,
                        employee_id=emp_id,
                        preference_type="PREFERRED_OFF",
                        target_date=td,
                        weekday=wd_val,
                        weight=wt_val,
                        satisfied=False,
                        actual_status=st_str,
                        actual_shift_id=ds_obj.shift_id if ds_obj else None,
                        message=f"Employee {emp_id} preferred off on {td} unmet: {reason_str}",
                        unsatisfied_reason=reason_str or None,
                    )
                )
        pref_outcomes_list.sort(key=lambda p: (p.employee_id, p.target_date or date.min, p.preference_id))
        for po in pref_outcomes_list:
            w = workloads.get(po.employee_id)
            if w is not None:
                w.preferences_evaluated += 1
                if po.satisfied:
                    w.preferences_satisfied += 1
                else:
                    w.preferences_unmet += 1

    hist_status_resp: Optional[HistoricalContextStatusResponse] = None
    if isinstance(notes.get("historical_context_status"), dict):
        try:
            hist_status_resp = HistoricalContextStatusResponse.model_validate(
                _merge_ack_into_historical_status(notes["historical_context_status"], notes)
            )
        except Exception:
            meta_warn = meta_warn or "Saved historical_context_status metadata in notes was malformed."

    # Safely parse optional structured sections from `roster_runs.notes`
    stage_results: List[StageExecutionResponse] = []
    if isinstance(notes.get("stage_results"), list):
        for item in notes["stage_results"]:
            if isinstance(item, dict):
                try:
                    stage_results.append(StageExecutionResponse.model_validate(item))
                except Exception:
                    meta_warn = meta_warn or "Some stage_results entries in notes were malformed and skipped."

    solver_stats: Optional[SolverStatisticsResponse] = None
    if isinstance(notes.get("solver_statistics"), dict):
        try:
            solver_stats = SolverStatisticsResponse.model_validate(notes["solver_statistics"])
        except Exception:
            meta_warn = meta_warn or "Saved solver_statistics metadata in notes was malformed."

    ledgers: Dict[str, PersistedWeeklyOffLedgerResponse] = {}
    if isinstance(notes.get("weekly_off_ledgers"), dict):
        for emp_id, l_dict in notes["weekly_off_ledgers"].items():
            if isinstance(l_dict, dict):
                try:
                    ledgers[str(emp_id)] = PersistedWeeklyOffLedgerResponse.model_validate(
                        {"employee_id": str(emp_id), **l_dict}
                    )
                except Exception:
                    meta_warn = meta_warn or "Saved weekly_off_ledgers metadata contained invalid entries."

    notes_reps_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    if isinstance(notes.get("replacement_off_requirements"), list):
        for r_dict in notes["replacement_off_requirements"]:
            if isinstance(r_dict, dict) and r_dict.get("employee_id") and r_dict.get("holiday_date"):
                notes_reps_by_key[(str(r_dict["employee_id"]), str(r_dict["holiday_date"]))] = r_dict

    db_obligations = db.scalars(
        select(RosterReplacementOffObligation)
        .options(joinedload(RosterReplacementOffObligation.employee))
        .filter(
            or_(
                RosterReplacementOffObligation.roster_run_id == roster_run_id,
                RosterReplacementOffObligation.origin_roster_run_id == roster_run_id,
            )
        )
        .order_by(
            RosterReplacementOffObligation.holiday_date.asc(),
            RosterReplacementOffObligation.obligation_id.asc(),
        )
    ).all()

    replacements: List[MappedReplacementOffResponse] = []
    if db_obligations:
        for ob in db_obligations:
            meta = notes_reps_by_key.get((ob.employee_id, ob.holiday_date.isoformat()), {})
            emp = ob.employee
            cand_raw = meta.get("eligible_candidate_dates") if isinstance(meta.get("eligible_candidate_dates"), list) else []
            checks_raw = (
                meta.get("validation_checks_required")
                if isinstance(meta.get("validation_checks_required"), list)
                else ["COVERAGE", "EMPLOYEE_CAPACITY", "WEEKLY_OFF_RULES", "AVAILABILITY"]
            )
            replacements.append(
                MappedReplacementOffResponse.model_validate(
                    {
                        "obligation_id": int(ob.obligation_id),
                        "origin_roster_run_id": int(ob.origin_roster_run_id),
                        "roster_run_id": int(ob.roster_run_id),
                        "employee_id": ob.employee_id,
                        "employee_code": emp.employee_code if emp else (meta.get("employee_code") or ob.employee_id),
                        "full_name": emp.full_name if emp else (meta.get("full_name") or ob.employee_id),
                        "holiday_date": ob.holiday_date,
                        "original_fixed_weekly_off_date": ob.holiday_date,
                        "holiday_id": ob.holiday_id,
                        "holiday_name": ob.holiday_name,
                        "status": ob.status,
                        "auto_approved_comp_off": False,
                        "is_carried_over": ob.is_carried_over,
                        "eligible_candidate_dates": [] if ob.status == "RESOLVED" else cand_raw,
                        "requires_carry_forward_review": (
                            False if ob.status == "RESOLVED" else ob.requires_carry_forward_review
                        ),
                        "reason": ob.source_reason,
                        "validation_checks_required": checks_raw,
                        "selected_replacement_date": ob.selected_replacement_date,
                        "resolved_by_user_id": ob.resolved_by_user_id,
                        "resolved_by_employee_id": ob.resolved_by_employee_id,
                        "resolver_snapshot": ob.resolver_snapshot,
                        "resolved_at": ob.resolved_at,
                        "resolution_notes": ob.resolution_notes,
                    }
                )
            )
    elif isinstance(notes.get("replacement_off_requirements"), list):
        for r_dict in notes["replacement_off_requirements"]:
            if isinstance(r_dict, dict):
                try:
                    enriched_r = dict(r_dict)
                    enriched_r.setdefault("original_fixed_weekly_off_date", r_dict.get("holiday_date"))
                    replacements.append(MappedReplacementOffResponse.model_validate(enriched_r))
                except Exception:
                    meta_warn = meta_warn or "Saved replacement_off_requirements contained invalid entries."

    status_counts: Dict[str, int] = {}
    for ds in mapped_schedules:
        status_counts[ds.status] = status_counts.get(ds.status, 0) + 1
    operating_slots = [c for c in coverage_results if c.is_operating]
    notes_summary = notes.get("summary") if isinstance(notes.get("summary"), dict) else {}

    summary = MappedResultSummaryResponse(
        num_employees=len({ds.employee_id for ds in mapped_schedules}),
        num_dates=len(dates) if has_solution else 0,
        total_day_schedules=len(mapped_schedules),
        status_counts=status_counts,
        total_assignments=len(mapped_assignments),
        primary_assignments=sum(1 for a in mapped_assignments if a.role_label == "PRIMARY"),
        backup_assignments=sum(1 for a in mapped_assignments if a.role_label == "BACKUP"),
        temporary_assignments=sum(1 for a in mapped_assignments if a.role_label == "TEMPORARY"),
        operating_coverage_slots=len(operating_slots),
        coverage_met_slots=sum(1 for c in operating_slots if c.coverage_status == "MET"),
        coverage_understaffed_slots=sum(1 for c in operating_slots if c.coverage_status == "UNDERSTAFFED"),
        coverage_overstaffed_slots=sum(1 for c in operating_slots if c.coverage_status == "OVERSTAFFED"),
        total_shortage_headcount=sum(int(c.required_value - c.actual_value) for c in diag_shortages if c.required_value is not None and c.actual_value is not None)
        if diag_shortages
        else sum(c.shortage_headcount for c in operating_slots),
        total_conflicts=len(mapped_conflicts),
        hard_error_count=len(hard_errors),
        diagnostic_shortage_count=len(diag_shortages),
        warning_count=len(warn_list),
        preference_conflict_count=len(pref_conflicts),
        pending_replacement_offs_count=sum(
            1 for r in replacements if r.status == "PENDING_MANAGER_SELECTION"
        ),
        preferences_evaluated=int(notes_summary.get("preferences_evaluated", 0) or 0),
        preferences_satisfied=int(notes_summary.get("preferences_satisfied", 0) or 0),
        preferences_unmet=int(notes_summary.get("preferences_unmet", len(pref_conflicts)) or 0),
    )

    solver_feasible = bool(notes.get("solver_feasible", has_solution and run.status in {"OPTIMAL", "FEASIBLE", "PUBLISHED"}))
    solver_optimal = bool(notes.get("solver_optimal", run.solver_status == "OPTIMAL" and is_valid))

    return RosterRunDetailResponse(
        roster_run_id=int(run.roster_run_id),
        roster_name=run.roster_name,
        solver_engine=str(notes.get("solver_engine") or "v1"),
        roster_month=run.roster_month,
        year=year,
        month=month,
        start_date=start_date,
        end_date=end_date,
        mode=run.mode,
        status=run.status,
        region_code=region_code,
        created_by=run.created_by,
        created_by_user_id=run.created_by_user_id,
        created_at=run.created_at,
        published_at=run.published_at,
        solver_status=run.solver_status,
        has_solution=has_solution,
        solver_feasible=solver_feasible,
        solver_optimal=solver_optimal,
        objective_value=float(run.objective_value) if run.objective_value is not None else None,
        runtime_seconds=float(run.solver_time_seconds) if run.solver_time_seconds is not None else None,
        stage_results=stage_results,
        solver_statistics=solver_stats,
        pre_solver_valid=bool(notes.get("pre_solver_valid", run.solver_status != "PRE_SOLVER_FAILED")),
        validation_status=val_status,
        independent_validation_completed=indep_done,
        is_valid=is_valid,
        is_publishable=is_publishable,
        publishability_reason=reason,
        validation_error_count=len(hard_errors) + len(diag_shortages),
        validation_warning_count=sum(1 for w in warn_list if w.severity == "WARNING"),
        validation_info_count=sum(1 for w in warn_list if w.severity == "INFO") + len(pref_conflicts),
        metadata_warning=meta_warn,
        day_schedules=mapped_schedules,
        assignments=mapped_assignments,
        coverage_results=coverage_results,
        employee_workloads=workloads,
        weekly_off_ledgers=ledgers,
        replacement_off_requirements=replacements,
        conflicts=mapped_conflicts,
        hard_constraint_errors=hard_errors,
        diagnostic_shortages=diag_shortages,
        warnings=warn_list,
        preference_conflicts=pref_conflicts,
        preference_outcomes=pref_outcomes_list,
        historical_context_status=hist_status_resp,
        summary=summary,
    )

