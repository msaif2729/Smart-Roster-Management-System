"""V2 Result & Conflict Mapping Layer (Phase 4).

Maps V2 CP-SAT solver outputs (``V2SolveResult``) and V2 independent validation
findings (``V2ValidationResult``) into the application's canonical
``MappedRosterResult`` dataclass consumed by ``app.solver.persistence`` and
FastAPI response schemas — without modifying any V1 solver logic.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.solver.capacity_utils import group_dates_by_iso_week
from app.solver.lexicographic_solver import (
    ExtractedCoverageShortage,
    SolverStatistics,
    StageExecutionResult,
)
from app.solver.model_builder import (
    EmployeeWeeklyOffLedger,
    PriorMonthEmployeeContext,
    WeeklyOffWeekBreakdown,
)
from app.solver.result_mapper import (
    EmployeeWorkloadSummary,
    MappedConflict,
    MappedCoverageResult,
    MappedDaySchedule,
    MappedPreferenceOutcome,
    MappedReplacementOffRequirement,
    MappedResultSummary,
    MappedRosterAssignment,
    MappedRosterResult,
)
from app.solver_v2.cp_solver import V2PreferenceOutcome, V2SolveResult
from app.solver_v2.data_loader import (
    CoverageRequirementData,
    V2SchedulingInputData,
    WorkingRuleData,
)
from app.solver_v2.pre_validator import PreSolverValidationResult, ValidationIssue
from app.solver_v2.validator import V2ValidationResult


_SEVERITY_RANK = {"INFO": 1, "WARNING": 2, "ERROR": 3, "CRITICAL": 4}
_VALID_STATUSES = {"OPTIMAL", "FEASIBLE"}


def _resolve_active_rule(
    data: V2SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> Optional[WorkingRuleData]:
    for r in data.working_rules.get((brand_id, process_id), []):
        if r.effective_from <= d and (r.effective_to is None or r.effective_to >= d):
            return r
    return None


def _resolve_active_coverage(
    data: V2SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> Optional[CoverageRequirementData]:
    for c in data.coverage_requirements.get((brand_id, process_id), []):
        if c.effective_from <= d and (c.effective_to is None or c.effective_to >= d):
            return c
    return None


def _map_day_schedules(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    flagged_emp_dates: Set[Tuple[str, date]],
) -> List[MappedDaySchedule]:
    if not solve_result.has_solution or solve_result.status not in _VALID_STATUSES:
        return []

    mapped: List[MappedDaySchedule] = []
    for ds in sorted(solve_result.day_schedules, key=lambda x: (x.employee_id, x.work_date)):
        emp = data.employees.get(ds.employee_id)
        sh = data.shifts.get(ds.shift_id) if ds.shift_id else None
        mapped.append(
            MappedDaySchedule(
                employee_id=ds.employee_id,
                employee_code=emp.employee_code if emp else ds.employee_id,
                full_name=emp.full_name if emp else ds.employee_id,
                pod_id=emp.pod_id if emp else None,
                work_date=ds.work_date,
                status=ds.status,
                shift_id=ds.shift_id,
                shift_code=sh.shift_code if sh else None,
                shift_name=sh.shift_name if sh else None,
                assigned_hours=round(ds.assigned_hours, 2),
                assigned_minutes=int(ds.assigned_minutes),
                shift_net_hours=round(ds.shift_net_hours, 2),
                shift_net_minutes=int(ds.shift_net_minutes),
                buffer_hours=round(ds.buffer_hours, 2),
                buffer_minutes=int(ds.buffer_minutes),
                absence_source_id=ds.absence_source_id,
                has_conflict=(ds.employee_id, ds.work_date) in flagged_emp_dates,
            )
        )
    return mapped


def _map_assignments(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
) -> List[MappedRosterAssignment]:
    if not solve_result.has_solution or solve_result.status not in _VALID_STATUSES:
        return []

    mapped: List[MappedRosterAssignment] = []
    for asg in sorted(
        solve_result.assignments,
        key=lambda x: (x.work_date, x.employee_id, x.brand_id, x.process_id),
    ):
        emp = data.employees.get(asg.employee_id)
        br = data.brands.get(asg.brand_id)
        pr = data.processes.get(asg.process_id)
        sh = data.shifts.get(asg.shift_id)
        role_val = asg.assignment_role or ("BACKUP" if asg.is_backup else "PRIMARY")
        mapped.append(
            MappedRosterAssignment(
                employee_id=asg.employee_id,
                employee_code=emp.employee_code if emp else asg.employee_id,
                full_name=emp.full_name if emp else asg.employee_id,
                pod_id=emp.pod_id if emp else None,
                work_date=asg.work_date,
                brand_id=asg.brand_id,
                brand_code=br.brand_code if br else asg.brand_id,
                brand_name=br.brand_name if br else asg.brand_id,
                process_id=asg.process_id,
                process_code=pr.process_code if pr else asg.process_id,
                process_name=pr.process_name if pr else asg.process_id,
                shift_id=asg.shift_id,
                shift_code=sh.shift_code if sh else None,
                shift_name=sh.shift_name if sh else None,
                assignment_status=asg.assignment_status,
                assigned_hours=round(asg.assigned_hours, 2),
                assigned_minutes=int(asg.assigned_minutes),
                is_backup=(role_val == "BACKUP"),
                role_label=role_val,
                is_manual_override=False,
            )
        )
    return mapped


def _build_coverage_results(
    data: V2SchedulingInputData,
    mapped_assignments: List[MappedRosterAssignment],
    has_solution: bool,
) -> List[MappedCoverageResult]:
    if not has_solution:
        return []

    assigned_by_slot: Dict[Tuple[str, str, date], Set[str]] = {}
    for a in mapped_assignments:
        assigned_by_slot.setdefault((a.brand_id, a.process_id, a.work_date), set()).add(a.employee_id)

    all_bps = sorted(set(data.working_rules.keys()) | set(data.coverage_requirements.keys()))
    results: List[MappedCoverageResult] = []
    for d in sorted(data.dates):
        for brand_id, process_id in all_bps:
            br = data.brands.get(brand_id)
            pr = data.processes.get(process_id)
            rule = _resolve_active_rule(data, brand_id, process_id, d)
            cov = _resolve_active_coverage(data, brand_id, process_id, d)
            is_open = False
            if rule is not None and rule.weekdays.get(d.weekday(), False):
                is_open = (rule.public_holiday_policy == "WORK") if data.is_public_holiday(d) else True

            emp_ids = sorted(assigned_by_slot.get((brand_id, process_id, d), set()))
            assigned_cnt = len(emp_ids)
            if not is_open:
                results.append(
                    MappedCoverageResult(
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
                        assigned_staff=assigned_cnt,
                        assigned_employee_ids=emp_ids,
                        required_hours_per_employee=0.0,
                        shortage_headcount=0,
                        overstaffed_headcount=assigned_cnt,
                        coverage_status="OVERSTAFFED" if assigned_cnt > 0 else "CLOSED",
                    )
                )
                continue

            min_staff = cov.minimum_staff if cov else 0
            max_staff = cov.maximum_staff if cov else None
            req_hours = cov.required_hours_per_employee if cov else 0.0
            shortage = max(0, min_staff - assigned_cnt)
            over = max(0, assigned_cnt - max_staff) if max_staff is not None else 0
            cov_status = "UNDERSTAFFED" if shortage > 0 else ("OVERSTAFFED" if over > 0 else "MET")

            results.append(
                MappedCoverageResult(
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
                    assigned_staff=assigned_cnt,
                    assigned_employee_ids=emp_ids,
                    required_hours_per_employee=req_hours,
                    shortage_headcount=shortage,
                    overstaffed_headcount=over,
                    coverage_status=cov_status,
                )
            )
    return results


def _expand_preference_outcomes(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    validation_result: Optional[V2ValidationResult],
    mapped_schedules: List[MappedDaySchedule],
) -> Tuple[List[MappedPreferenceOutcome], List[Dict[str, Any]]]:
    """Expand verified per-preference outcomes cleanly for API responses and notes metadata."""
    if not solve_result.has_solution or solve_result.status not in _VALID_STATUSES:
        return [], []

    v2_outcomes: List[V2PreferenceOutcome] = (
        validation_result.verified_preference_outcomes
        if validation_result is not None and validation_result.verified_preference_outcomes
        else solve_result.preference_outcomes
    )
    sched_map = {(ds.employee_id, ds.work_date): ds for ds in mapped_schedules}
    mapped_rows: List[MappedPreferenceOutcome] = []
    notes_rows: List[Dict[str, Any]] = []

    for pref in v2_outcomes:
        sat_set = set(pref.satisfied_dates)
        notes_rows.append(
            {
                "preference_id": pref.preference_id,
                "employee_id": pref.employee_id,
                "weekday": pref.weekday,
                "specific_date": pref.specific_date.isoformat() if pref.specific_date else None,
                "weight": pref.weight,
                "satisfied": pref.satisfied,
                "satisfied_dates": [d.isoformat() for d in pref.satisfied_dates],
                "missed_dates": [d.isoformat() for d in pref.missed_dates],
                "unsatisfied_reasons": dict(pref.unsatisfied_reasons),
            }
        )
        for td in pref.target_dates:
            ds = sched_map.get((pref.employee_id, td))
            sat = td in sat_set
            reason = pref.unsatisfied_reasons.get(td.isoformat(), "")
            msg = (
                f"Employee {pref.employee_id} preferred off on {td} honored ({ds.status if ds else 'WEEKLY_OFF'})."
                if sat
                else f"Employee {pref.employee_id} preferred off on {td} unmet: {reason}"
            )
            mapped_rows.append(
                MappedPreferenceOutcome(
                    preference_id=pref.preference_id,
                    employee_id=pref.employee_id,
                    preference_type="PREFERRED_OFF",
                    target_date=td,
                    weekday=pref.weekday,
                    preferred_shift_id=None,
                    weight=pref.weight,
                    satisfied=sat,
                    actual_status=ds.status if ds else None,
                    actual_shift_id=ds.shift_id if ds else None,
                    message=msg,
                )
            )
    return mapped_rows, notes_rows


def _build_weekly_off_ledgers(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    prior_ctx: Optional[Dict[str, PriorMonthEmployeeContext]],
) -> Dict[str, EmployeeWeeklyOffLedger]:
    """Build compatible EmployeeWeeklyOffLedger summaries from V2 policies & schedules."""
    ctx_map = prior_ctx or {}
    weeks = group_dates_by_iso_week(data.dates)
    sched_map = {(ds.employee_id, ds.work_date): ds for ds in solve_result.day_schedules}
    pending_by_emp_date = {
        (r.employee_id, r.holiday_date): r
        for r in solve_result.replacement_off_requirements
        if r.status == "PENDING_MANAGER_SELECTION"
    }
    carried_counts: Dict[str, int] = {}
    for r in solve_result.replacement_off_requirements:
        if r.status == "PENDING_MANAGER_SELECTION" and r.is_carried_over:
            carried_counts[r.employee_id] = carried_counts.get(r.employee_id, 0) + 1

    ledgers: Dict[str, EmployeeWeeklyOffLedger] = {}
    for emp_id in sorted(data.employees.keys()):
        ctx = ctx_map.get(emp_id)
        breakdowns: List[WeeklyOffWeekBreakdown] = []
        total_accrued_7 = 0
        total_required = 0
        total_fixed_absorbed = 0
        current_pending_rep = 0

        for idx, (yr, wk, wdates) in enumerate(weeks):
            week_acc_7 = 0
            avail_non_abs = 0
            fixed_cnt = 0
            fixed_abs = 0
            pend_rep = 0
            pols = []
            for d in wdates:
                pol = data.get_weekly_off_policy(emp_id, d)
                pols.append(pol)
                if pol is not None:
                    week_acc_7 += pol.offs_per_week
                if data.get_absence(emp_id, d) is None:
                    avail_non_abs += 1
                if pol is not None and pol.policy_type == "FIXED" and d.weekday() in pol.fixed_weekdays:
                    fixed_cnt += 1
                    if data.get_absence(emp_id, d) is not None:
                        fixed_abs += 1
                    elif data.is_public_holiday(d) and (emp_id, d) in pending_by_emp_date:
                        pend_rep += 1

            actual_offs = sum(
                1
                for d in wdates
                if sched_map.get((emp_id, d)) and sched_map[(emp_id, d)].status == "WEEKLY_OFF"
            )
            total_accrued_7 += week_acc_7
            total_required += actual_offs
            total_fixed_absorbed += fixed_abs
            current_pending_rep += pend_rep
            breakdowns.append(
                WeeklyOffWeekBreakdown(
                    iso_year=yr,
                    iso_week=wk,
                    dates_in_month=list(wdates),
                    accrued_sevenths=week_acc_7,
                    prior_boundary_offs_credited=(ctx.boundary_week_actual_offs if idx == 0 and ctx else 0),
                    required_offs_in_month=actual_offs,
                    available_non_absent_days=avail_non_abs,
                    fixed_off_days_count=fixed_cnt,
                    fixed_absorbed_count=fixed_abs,
                    pending_replacement_offs_count=pend_rep,
                )
            )

        carried_cnt = carried_counts.get(emp_id, 0)
        tot_pend = carried_cnt + current_pending_rep
        ledgers[emp_id] = EmployeeWeeklyOffLedger(
            employee_id=emp_id,
            prior_carry_forward_sevenths=0,
            boundary_week_prior_accrual_sevenths=(ctx.boundary_week_prior_accrual_sevenths if ctx else 0),
            current_period_accrual_sevenths=total_accrued_7,
            total_accrued_sevenths=total_accrued_7,
            gross_monthly_target_offs=total_required,
            actual_offs_already_taken=(ctx.boundary_week_actual_offs if ctx else 0),
            fixed_absorbed_adjustment=total_fixed_absorbed,
            remaining_required_offs=total_required,
            ending_fractional_balance_sevenths=7 * tot_pend,
            pending_replacement_offs_count=tot_pend,
            pending_replacement_sevenths=7 * tot_pend,
            post_replacement_fractional_balance_sevenths=0,
            carried_pending_replacement_offs_count=carried_cnt,
            current_period_pending_replacement_offs_count=current_pending_rep,
            weekly_breakdown=breakdowns,
        )
    return ledgers


def _map_replacement_offs(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
) -> List[MappedReplacementOffRequirement]:
    mapped: List[MappedReplacementOffRequirement] = []
    for req in sorted(solve_result.replacement_off_requirements, key=lambda r: (r.holiday_date, r.employee_id)):
        emp = data.employees.get(req.employee_id)
        mapped.append(
            MappedReplacementOffRequirement(
                employee_id=req.employee_id,
                employee_code=emp.employee_code if emp else req.employee_id,
                full_name=emp.full_name if emp else req.employee_id,
                holiday_date=req.holiday_date,
                holiday_id=req.holiday_id,
                holiday_name=req.holiday_name,
                status=req.status,
                auto_approved_comp_off=False,
                is_carried_over=req.is_carried_over,
                eligible_candidate_dates=list(req.eligible_candidate_dates),
                requires_carry_forward_review=req.requires_carry_forward_review,
                reason=req.reason,
                validation_checks_required=("COVERAGE", "EMPLOYEE_CAPACITY", "WEEKLY_OFF_RULES", "AVAILABILITY"),
                obligation_id=req.obligation_id,
                selected_replacement_date=req.selected_replacement_date,
            )
        )
    return mapped


def _build_conflicts(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    validation_result: Optional[V2ValidationResult],
    pre_solver_result: Optional[PreSolverValidationResult],
    pref_outcomes: List[MappedPreferenceOutcome],
    pref_notes_rows: List[Dict[str, Any]],
) -> Tuple[List[MappedConflict], Set[Tuple[str, date]]]:
    registry: Dict[Tuple[Any, ...], MappedConflict] = {}
    ordered_keys: List[Tuple[Any, ...]] = []

    def _merge(c: MappedConflict) -> None:
        key = (
            c.conflict_code,
            c.conflict_category,
            c.employee_id,
            c.conflict_date,
            c.brand_id,
            c.process_id,
            c.shift_id,
        )
        if key not in registry:
            registry[key] = c
            ordered_keys.append(key)
        else:
            ex = registry[key]
            for st in c.source_stages:
                if st not in ex.source_stages:
                    ex.source_stages.append(st)
            if _SEVERITY_RANK.get(c.severity, 0) > _SEVERITY_RANK.get(ex.severity, 0):
                ex.severity = c.severity

    def _add_issue(issue: ValidationIssue, stage: str) -> None:
        cat = "HARD_CONSTRAINT_ERROR" if issue.is_blocking else "WARNING"
        sev = "ERROR" if issue.is_blocking else (issue.severity if issue.severity in _SEVERITY_RANK else "WARNING")
        if issue.code == "COVERAGE_SHORTAGE_HEADCOUNT" and solve_result.mode == "DIAGNOSTIC":
            cat = "DIAGNOSTIC_SHORTAGE"
        _merge(
            MappedConflict(
                conflict_code=issue.code,
                conflict_category=cat,
                severity=sev,
                message=issue.message,
                employee_id=issue.employee_id,
                conflict_date=issue.conflict_date,
                brand_id=issue.brand_id,
                process_id=issue.process_id,
                shift_id=issue.shift_id,
                source_stages=[stage],
                details=issue.details,
            )
        )

    if pre_solver_result is not None:
        for issue in pre_solver_result.issues:
            _add_issue(issue, "v2_pre_validator")

    for det in solve_result.deterministic_conflicts:
        _merge(
            MappedConflict(
                conflict_code=det.code,
                conflict_category="HARD_CONSTRAINT_ERROR",
                severity=det.severity if det.severity in _SEVERITY_RANK else "ERROR",
                message=det.message,
                employee_id=det.employee_id,
                conflict_date=det.conflict_date,
                brand_id=det.brand_id,
                process_id=det.process_id,
                required_value=det.required_value,
                actual_value=det.actual_value,
                source_stages=["v2_diagnostics"],
                details=det.details,
            )
        )

    for sh in solve_result.coverage_shortages:
        _merge(
            MappedConflict(
                conflict_code=sh.conflict_code,
                conflict_category="DIAGNOSTIC_SHORTAGE",
                severity="ERROR",
                message=(
                    f"Coverage shortage on {sh.work_date} for ({sh.brand_id}, {sh.process_id}): "
                    f"required {sh.required_min_staff}, assigned {sh.assigned_staff}, shortage={sh.shortage_headcount}."
                ),
                conflict_date=sh.work_date,
                brand_id=sh.brand_id,
                process_id=sh.process_id,
                required_value=float(sh.required_min_staff),
                actual_value=float(sh.assigned_staff),
                source_stages=["v2_cp_solver"],
            )
        )

    if validation_result is None:
        _merge(
            MappedConflict(
                conflict_code="INDEPENDENT_VALIDATION_MISSING",
                conflict_category="HARD_CONSTRAINT_ERROR",
                severity="ERROR",
                message="Independent V2 validation has not completed; roster is not publishable.",
                source_stages=["v2_mapper"],
            )
        )
    else:
        for issue in validation_result.issues:
            _add_issue(issue, "v2_validator")

    reasons_lookup: Dict[Tuple[str, date], str] = {}
    for row in pref_notes_rows:
        for d_iso, rsn in row.get("unsatisfied_reasons", {}).items():
            reasons_lookup[(row["preference_id"], date.fromisoformat(d_iso))] = rsn

    for po in pref_outcomes:
        if po.satisfied:
            continue
        reason = reasons_lookup.get((po.preference_id, po.target_date), "") if po.target_date else ""
        _merge(
            MappedConflict(
                conflict_code="PREFERENCE_OFF_UNMET",
                conflict_category="PREFERENCE",
                severity="INFO",
                message=po.message,
                employee_id=po.employee_id,
                conflict_date=po.target_date,
                source_stages=["v2_preference_evaluator"],
                details={
                    "preference_id": po.preference_id,
                    "weight": po.weight,
                    "actual_status": po.actual_status,
                    "unsatisfied_reason": reason,
                },
            )
        )

    conflicts = [registry[k] for k in ordered_keys]
    flagged = {
        (c.employee_id, c.conflict_date)
        for c in conflicts
        if c.employee_id is not None
        and c.conflict_date is not None
        and c.conflict_category in {"HARD_CONSTRAINT_ERROR", "DIAGNOSTIC_SHORTAGE"}
    }
    return conflicts, flagged


def _build_workloads(
    data: V2SchedulingInputData,
    mapped_schedules: List[MappedDaySchedule],
    mapped_assignments: List[MappedRosterAssignment],
    pref_outcomes: List[MappedPreferenceOutcome],
) -> Dict[str, EmployeeWorkloadSummary]:
    workloads: Dict[str, EmployeeWorkloadSummary] = {}
    for emp_id, emp in sorted(data.employees.items()):
        workloads[emp_id] = EmployeeWorkloadSummary(
            employee_id=emp_id,
            employee_code=emp.employee_code,
            full_name=emp.full_name,
            pod_id=emp.pod_id,
        )
    for ds in mapped_schedules:
        wl = workloads.get(ds.employee_id)
        if wl is None:
            continue
        if ds.status == "WORK":
            wl.work_days += 1
            wl.total_shift_net_hours = round(wl.total_shift_net_hours + ds.shift_net_hours, 2)
            wl.total_allocated_workload_hours = round(wl.total_allocated_workload_hours + ds.assigned_hours, 2)
            wl.total_buffer_hours = round(wl.total_buffer_hours + ds.buffer_hours, 2)
            if ds.shift_id:
                wl.shift_counts[ds.shift_id] = wl.shift_counts.get(ds.shift_id, 0) + 1
        elif ds.status == "WEEKLY_OFF":
            wl.weekly_off_days += 1
        elif ds.status == "HOLIDAY":
            wl.holiday_days += 1
        elif ds.status == "LEAVE":
            wl.leave_days += 1
        elif ds.status == "COMP_OFF":
            wl.comp_off_days += 1
        elif ds.status == "UNAVAILABLE":
            wl.unavailable_days += 1
        elif ds.status == "UNSCHEDULED":
            wl.unscheduled_days += 1

    for a in mapped_assignments:
        wl = workloads.get(a.employee_id)
        if wl is not None:
            wl.total_process_allocations += 1
            if a.is_backup:
                wl.backup_allocation_count += 1

    for po in pref_outcomes:
        wl = workloads.get(po.employee_id)
        if wl is not None:
            wl.preferences_evaluated += 1
            if po.satisfied:
                wl.preferences_satisfied += 1
            else:
                wl.preferences_unmet += 1
    return workloads


def _build_historical_context_status(
    data: V2SchedulingInputData,
    validation_result: Optional[V2ValidationResult],
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContext]],
) -> Dict[str, Any]:
    """Summarize whether previous-month boundary history was available and verified."""
    ctx_map = prior_month_context or {}
    emp_ids = set(data.employees.keys())
    has_prior_run = data.published_prior_run_id is not None
    hist_codes = {
        i.code
        for i in (validation_result.issues if validation_result is not None else [])
        if i.code
        in {
            "HISTORICAL_REST_DATA_MISSING",
            "HISTORICAL_CAPACITY_DATA_MISSING",
            "PARTIAL_HISTORICAL_REST_DATA_MISSING",
            "PARTIAL_HISTORICAL_CAPACITY_DATA_MISSING",
        }
    }
    loader_codes = {
        w.code
        for w in data.warnings
        if w.code in {"HISTORICAL_REST_DATA_MISSING", "HISTORICAL_CAPACITY_DATA_MISSING", "PARTIAL_HISTORICAL_REST_DATA_MISSING"}
    }
    all_missing_codes = hist_codes | loader_codes

    unverified_checks: List[str] = []
    if not has_prior_run or "HISTORICAL_REST_DATA_MISSING" in all_missing_codes or "PARTIAL_HISTORICAL_REST_DATA_MISSING" in all_missing_codes or data.missing_day_0_employees:
        unverified_checks.append("DAY_1_SHIFT_REST")
    if data.dates and data.start_date.weekday() > 0:
        if (
            not has_prior_run
            or "HISTORICAL_CAPACITY_DATA_MISSING" in all_missing_codes
            or "PARTIAL_HISTORICAL_CAPACITY_DATA_MISSING" in all_missing_codes
            or any(not (ctx_map.get(eid) and ctx_map[eid].has_published_history) for eid in emp_ids)
        ):
            unverified_checks.extend(["BOUNDARY_WEEK_CAPACITY", "BOUNDARY_WEEK_WEEKLY_OFFS"])

    if not has_prior_run:
        with_hist = sum(1 for eid in emp_ids if ctx_map.get(eid) and ctx_map[eid].has_published_history)
    else:
        missing_set = set(data.missing_day_0_employees)
        if data.dates and data.start_date.weekday() > 0:
            missing_set |= {
                eid for eid in emp_ids if not (ctx_map.get(eid) and ctx_map[eid].has_published_history)
            }
        with_hist = len(emp_ids - missing_set)
    missing_hist = max(0, len(emp_ids) - with_hist)

    fully_verified = bool(has_prior_run and not unverified_checks and missing_hist == 0)
    if validation_result is not None and getattr(validation_result, "historical_status", None):
        historical_status = validation_result.historical_status
    elif has_prior_run and (unverified_checks or missing_hist > 0):
        historical_status = "PARTIAL_MISSING"
    elif not has_prior_run and unverified_checks:
        historical_status = "COLD_START_MISSING"
    else:
        historical_status = "COMPLETE"

    requires_ack = (historical_status == "COLD_START_MISSING")
    if fully_verified:
        summary = (
            f"Verified previous-month history loaded from published run {data.published_prior_run_id}; "
            "Day 1 shift rest and boundary-week checks verified."
        )
    elif historical_status == "PARTIAL_MISSING":
        summary = (
            f"Published previous-month run {data.published_prior_run_id} loaded, but {missing_hist} active "
            f"employee(s) lack complete boundary history; unverified checks: {', '.join(unverified_checks)}. "
            "Publishing blocked by default."
        )
    elif historical_status == "COLD_START_MISSING":
        summary = (
            "No published previous-month roster found (cold start); history was not fabricated. "
            f"Unverified boundary checks: {', '.join(unverified_checks) or 'DAY_1_SHIFT_REST'}. "
            "Publishing blocked until explicitly acknowledged by ADMIN or OPERATIONS_MANAGER."
        )
    else:
        summary = "Historical boundary checks evaluated."

    return {
        "historical_status": historical_status,
        "has_published_prior_month": has_prior_run,
        "prior_month": data.prior_month.isoformat() if data.prior_month else None,
        "published_prior_run_id": data.published_prior_run_id,
        "employees_with_history_count": with_hist,
        "employees_missing_history_count": missing_hist,
        "boundary_checks_fully_verified": fully_verified,
        "unverified_checks": unverified_checks,
        "requires_cold_start_acknowledgement": requires_ack,
        "cold_start_acknowledged": False,
        "acknowledged_by": None,
        "acknowledged_by_role": None,
        "acknowledged_at": None,
        "acknowledgement_reason": None,
        "summary": summary,
    }


def map_v2_roster_result(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    validation_result: Optional[V2ValidationResult],
    *,
    pre_solver_result: Optional[PreSolverValidationResult] = None,
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
) -> Tuple[MappedRosterResult, Dict[str, Any]]:
    """Map V2 solve + independent validation into ``MappedRosterResult`` and extra metadata notes."""
    prelim_schedules = _map_day_schedules(data, solve_result, set())
    pref_outcomes, pref_notes_rows = _expand_preference_outcomes(
        data, solve_result, validation_result, prelim_schedules
    )
    conflicts, flagged_emp_dates = _build_conflicts(
        data, solve_result, validation_result, pre_solver_result, pref_outcomes, pref_notes_rows
    )

    mapped_schedules = _map_day_schedules(data, solve_result, flagged_emp_dates)
    has_solution = bool(solve_result.has_solution and solve_result.status in _VALID_STATUSES)
    mapped_assignments = _map_assignments(data, solve_result)
    coverage_results = _build_coverage_results(data, mapped_assignments, has_solution)
    workloads = _build_workloads(data, mapped_schedules, mapped_assignments, pref_outcomes)
    ledgers = _build_weekly_off_ledgers(data, solve_result, prior_month_context)
    replacement_offs = _map_replacement_offs(data, solve_result)

    indep_done = validation_result is not None
    is_valid = bool(indep_done and validation_result.is_valid and has_solution)
    is_publishable = bool(
        indep_done
        and validation_result.is_valid
        and validation_result.is_publishable
        and solve_result.mode == "STRICT"
        and has_solution
    )

    if solve_result.status == "MODEL_INVALID":
        rec_status = "FAILED"
    elif not has_solution:
        rec_status = "INFEASIBLE" if solve_result.status == "INFEASIBLE" else "FAILED"
    elif solve_result.mode == "STRICT" and not is_valid:
        rec_status = "FAILED"
    else:
        rec_status = solve_result.status

    if not indep_done:
        val_status = "NOT_VALIDATED"
        pub_reason = "Independent V2 validation has not completed; roster cannot be published."
    else:
        val_status = validation_result.validation_status
        pub_reason = validation_result.publishability_reason

    status_counts: Dict[str, int] = {}
    shift_counts: Dict[str, int] = {}
    for ds in mapped_schedules:
        status_counts[ds.status] = status_counts.get(ds.status, 0) + 1
    for emp_wl in workloads.values():
        shift_counts[emp_wl.employee_id] = emp_wl.work_days

    pri_cnt = sum(1 for a in mapped_assignments if a.role_label == "PRIMARY")
    bkp_cnt = sum(1 for a in mapped_assignments if a.role_label == "BACKUP")
    tmp_cnt = sum(1 for a in mapped_assignments if a.role_label == "TEMPORARY")
    op_slots = [c for c in coverage_results if c.is_operating]

    shortages = list(solve_result.coverage_shortages)
    tot_shortage = sum(s.shortage_headcount for s in shortages)
    hard_errs = [c for c in conflicts if c.conflict_category == "HARD_CONSTRAINT_ERROR"]
    diag_shs = [c for c in conflicts if c.conflict_category == "DIAGNOSTIC_SHORTAGE"]
    warns = [c for c in conflicts if c.conflict_category == "WARNING"]
    pref_confs = [c for c in conflicts if c.conflict_category == "PREFERENCE"]

    summary = MappedResultSummary(
        num_employees=len(data.employees),
        num_dates=len(data.dates),
        total_day_schedules=len(mapped_schedules),
        status_counts=status_counts,
        total_assignments=len(mapped_assignments),
        primary_assignments=pri_cnt,
        backup_assignments=bkp_cnt,
        temporary_assignments=tmp_cnt,
        operating_coverage_slots=len(op_slots),
        coverage_met_slots=sum(1 for c in op_slots if c.coverage_status == "MET"),
        coverage_understaffed_slots=sum(1 for c in op_slots if c.coverage_status == "UNDERSTAFFED"),
        coverage_overstaffed_slots=sum(1 for c in op_slots if c.coverage_status == "OVERSTAFFED"),
        total_shortage_headcount=tot_shortage,
        total_conflicts=len(conflicts),
        hard_error_count=len(hard_errs),
        diagnostic_shortage_count=len(diag_shs),
        warning_count=len(warns),
        preference_conflict_count=len(pref_confs),
        pending_replacement_offs_count=sum(1 for r in replacement_offs if r.status == "PENDING_MANAGER_SELECTION"),
        preferences_evaluated=len(pref_outcomes),
        preferences_satisfied=sum(1 for p in pref_outcomes if p.satisfied),
        preferences_unmet=sum(1 for p in pref_outcomes if not p.satisfied),
    )

    stage_res = StageExecutionResult(
        stage_index=1,
        stage_name="V2_SINGLE_MODEL_SOLVE",
        status=solve_result.status,
        is_proven_optimal=solve_result.solver_optimal,
        objective_value=solve_result.objective_value,
        best_objective_bound=solve_result.best_objective_bound,
        locked_bound=None,
        runtime_seconds=solve_result.runtime_seconds,
        wall_time_seconds=solve_result.wall_time_seconds,
        num_conflicts=solve_result.num_conflicts,
        num_branches=solve_result.num_branches,
        executed=(solve_result.solve_calls > 0),
    )
    stats = SolverStatistics(
        total_runtime_seconds=solve_result.runtime_seconds,
        total_solver_wall_time_seconds=solve_result.wall_time_seconds,
        total_conflicts=solve_result.num_conflicts,
        total_branches=solve_result.num_branches,
        num_employees=len(data.employees),
        num_dates=len(data.dates),
        total_shifts_assigned=sum(1 for ds in mapped_schedules if ds.status == "WORK"),
        total_process_allocations=len(mapped_assignments),
        total_backup_allocations=bkp_cnt,
        total_temporary_allocations=tmp_cnt,
        total_shortage_headcount=tot_shortage,
        shortage_events_count=len(shortages),
        employee_shift_counts=shift_counts,
        status_counts=status_counts,
        stages_required=1,
        stages_completed=1 if solve_result.solve_calls > 0 else 0,
        stages_optimal=1 if solve_result.solver_optimal else 0,
        all_required_stages_optimal=solve_result.solver_optimal,
        non_optimal_stage_indices=[] if solve_result.solver_optimal else [1],
    )

    mapped = MappedRosterResult(
        year=data.year,
        month=data.month,
        start_date=data.start_date,
        end_date=data.end_date,
        mode=solve_result.mode,
        recommended_run_status=rec_status,
        is_valid=is_valid,
        is_publishable=is_publishable,
        publishability_reason=pub_reason,
        solver_status=solve_result.status,
        has_solution=has_solution,
        solver_feasible=solve_result.solver_feasible,
        solver_optimal=solve_result.solver_optimal,
        objective_value=solve_result.objective_value,
        runtime_seconds=solve_result.runtime_seconds,
        stage_results=[stage_res],
        solver_statistics=stats,
        validation_status=val_status,
        independent_validation_completed=indep_done,
        validation_error_count=validation_result.error_count if validation_result else 0,
        validation_warning_count=validation_result.warning_count if validation_result else 0,
        validation_info_count=validation_result.info_count if validation_result else 0,
        day_schedules=mapped_schedules,
        assignments=mapped_assignments,
        coverage_results=coverage_results,
        coverage_shortages=[
            ExtractedCoverageShortage(
                brand_id=s.brand_id,
                process_id=s.process_id,
                work_date=s.work_date,
                required_min_staff=s.required_min_staff,
                assigned_staff=s.assigned_staff,
                shortage_headcount=s.shortage_headcount,
                conflict_code=s.conflict_code,
                severity=s.severity,
            )
            for s in shortages
        ],
        employee_workloads=workloads,
        weekly_off_ledgers=ledgers,
        replacement_off_requirements=replacement_offs,
        preference_outcomes=pref_outcomes,
        conflicts=conflicts,
        summary=summary,
    )

    extra_notes = {
        "solve_calls": solve_result.solve_calls,
        "v2_preference_outcomes": pref_notes_rows,
        "historical_context_status": _build_historical_context_status(
            data, validation_result, prior_month_context
        ),
    }
    return mapped, extra_notes
