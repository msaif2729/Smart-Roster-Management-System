"""Independent V2 Roster Solution Validator (Phase 3).

Independently re-verifies every mandatory constraint and preference outcome
from original ``V2SchedulingInputData`` without trusting CP-SAT status,
``solver_optimal``, or ``solve_result.preference_outcomes``:
1. Structural completeness across all active employees and month dates.
2. Active effective-dated employee assignments and active process qualifications.
3. Operating calendar rules (weekday flags and public holiday policies).
4. Minimum and maximum staffing coverage (any shortage is blocking).
5. Approved leave, comp-off, and unavailability enforcement.
6. Daily capacity, shift net-hour packing, ISO/partial-week capacity, rest >= min_rest,
   and optional brand limits when configured.
7. Explicit weekly-off policies vs scheduling_defaults inheritance, FIXED vs FLEXIBLE
   min/max bounds (explicit `is not None`), and replacement-off obligations without
   auto-approving comp-offs.
8. Independent recalculation and cross-check of employee weekly-off preference
   satisfaction and unsatisfied reasons.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.solver.capacity_utils import (
    compute_weekly_capacity_limit_minutes,
    group_dates_by_iso_week,
)
from app.solver.model_builder import PriorMonthEmployeeContext
from app.solver_v2.cp_solver import (
    ExtractedDaySchedule,
    ExtractedProcessAssignment,
    ProposedReplacementOffRequirement,
    V2PreferenceOutcome,
    V2SolveResult,
    V2SolverConfig,
    _classify_unsatisfied_preference_reason,
    _effective_brand_cap,
)
from app.solver_v2.data_loader import V2SchedulingInputData, WeeklyOffPolicyData
from app.solver_v2.pre_validator import ValidationIssue


VALID_DAY_STATUSES = {
    "WORK",
    "WEEKLY_OFF",
    "LEAVE",
    "COMP_OFF",
    "HOLIDAY",
    "UNAVAILABLE",
    "UNSCHEDULED",
}
VALID_ROLES = {"PRIMARY", "BACKUP", "TEMPORARY"}
_SOLUTION_STATUSES = {"OPTIMAL", "FEASIBLE"}


@dataclass
class V2ValidationResult:
    """Complete independent verification output for a V2 solver run."""

    is_valid: bool
    is_publishable: bool
    validation_status: str  # 'PASSED', 'PASSED_WITH_WARNINGS', 'FAILED'
    mode: str
    error_count: int
    warning_count: int
    info_count: int
    publishability_reason: str
    historical_status: str = "COMPLETE"  # COMPLETE, COLD_START_MISSING, PARTIAL_MISSING
    issues: List[ValidationIssue] = field(default_factory=list)
    verified_preference_outcomes: List[V2PreferenceOutcome] = field(default_factory=list)
    verified_weekly_capacity_limits_minutes: Dict[Tuple[str, int, int], int] = field(default_factory=dict)

    @property
    def blocking_errors(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.is_blocking]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [i for i in self.issues if not i.is_blocking]

    @property
    def error_codes(self) -> Set[str]:
        return {i.code for i in self.issues if i.is_blocking}


def _add_issue(
    issues: List[ValidationIssue],
    *,
    code: str,
    severity: str,
    category: str,
    message: str,
    is_blocking: bool,
    employee_id: Optional[str] = None,
    conflict_date: Optional[date] = None,
    brand_id: Optional[str] = None,
    process_id: Optional[str] = None,
    shift_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    issues.append(
        ValidationIssue(
            code=code,
            severity=severity,
            category=category,
            message=message,
            is_blocking=is_blocking,
            employee_id=employee_id,
            conflict_date=conflict_date,
            brand_id=brand_id,
            process_id=process_id,
            shift_id=shift_id,
            details=details,
        )
    )


def _resolve_expected_policy_for_date(
    data: V2SchedulingInputData,
    emp_id: str,
    d: date,
) -> Optional[WeeklyOffPolicyData]:
    """Independently resolve policy: explicit employee record overrides scheduling_defaults."""
    recs = [
        p for p in data.weekly_off_policy_records.get(emp_id, [])
        if (p.effective_from is None or p.effective_from <= d)
        and (p.effective_to is None or p.effective_to >= d)
    ]
    if len(recs) == 1:
        return recs[0]
    if len(recs) > 1:
        return None
    dfl = data.scheduling_defaults
    return WeeklyOffPolicyData(
        policy_id=None,
        employee_id=emp_id,
        offs_per_week=dfl.default_min_offs_per_week,
        max_offs_per_week=dfl.default_max_offs_per_week,
        policy_type=dfl.default_weekly_off_policy_type,
        fixed_weekdays=[],
        effective_from=data.start_date,
        effective_to=data.end_date,
        is_configured=True,
        source="SCHEDULING_DEFAULTS",
    )


def _effective_assignments_lookup(
    data: V2SchedulingInputData,
) -> Dict[Tuple[str, date], Dict[Tuple[str, str], List[Any]]]:
    """Build date-filtered raw active assignment map directly from data.assignments."""
    eff: Dict[Tuple[str, date], Dict[Tuple[str, str], List[Any]]] = {}
    for asg in data.assignments:
        if not asg.is_active:
            continue
        for d in data.dates:
            if asg.valid_from <= d and (asg.valid_to is None or asg.valid_to >= d):
                eff.setdefault((asg.employee_id, d), {}).setdefault((asg.brand_id, asg.process_id), []).append(asg)
    return eff


def _validate_structure(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    issues: List[ValidationIssue],
) -> Tuple[
    Dict[Tuple[str, date], ExtractedDaySchedule],
    Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    bool,
]:
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule] = {}
    asg_by_ed: Dict[Tuple[str, date], List[ExtractedProcessAssignment]] = {}

    if not solve_result.has_solution or solve_result.status not in _SOLUTION_STATUSES:
        _add_issue(
            issues,
            code="NO_FEASIBLE_ROSTER_SOLUTION",
            severity="ERROR",
            category="SOLVER",
            message=f"Solver did not produce a feasible roster (status={solve_result.status}).",
            is_blocking=True,
        )
        return schedule_map, asg_by_ed, False

    expected_dates = set(data.dates)
    for ds in solve_result.day_schedules:
        if ds.employee_id not in data.employees:
            _add_issue(
                issues,
                code="UNKNOWN_EMPLOYEE_IN_SCHEDULE",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Schedule contains unknown/inactive employee '{ds.employee_id}'.",
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
            )
            continue
        if ds.work_date not in expected_dates:
            _add_issue(
                issues,
                code="OUT_OF_PERIOD_DATE_IN_SCHEDULE",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Schedule for {ds.employee_id} contains out-of-period date {ds.work_date}.",
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
            )
            continue
        key = (ds.employee_id, ds.work_date)
        if key in schedule_map:
            _add_issue(
                issues,
                code="DUPLICATE_DAY_SCHEDULE",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Duplicate day schedule for {ds.employee_id} on {ds.work_date}.",
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
            )
            continue
        schedule_map[key] = ds

        if ds.status not in VALID_DAY_STATUSES:
            _add_issue(
                issues,
                code="INVALID_DAY_STATUS",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Invalid day status '{ds.status}' for {ds.employee_id} on {ds.work_date}.",
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
            )
        elif ds.status == "WORK":
            if ds.shift_id is None or ds.shift_id not in data.shifts:
                _add_issue(
                    issues,
                    code="WORK_DAY_MISSING_VALID_SHIFT",
                    severity="ERROR",
                    category="STRUCTURE",
                    message=f"WORK schedule for {ds.employee_id} on {ds.work_date} has invalid shift_id '{ds.shift_id}'.",
                    is_blocking=True,
                    employee_id=ds.employee_id,
                    conflict_date=ds.work_date,
                    shift_id=ds.shift_id,
                )
        elif ds.shift_id is not None:
            _add_issue(
                issues,
                code="NON_WORK_DAY_HAS_SHIFT",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Non-WORK status '{ds.status}' for {ds.employee_id} on {ds.work_date} carries shift '{ds.shift_id}'.",
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
                shift_id=ds.shift_id,
            )

    for emp_id in sorted(data.employees.keys()):
        for d in data.dates:
            if (emp_id, d) not in schedule_map:
                _add_issue(
                    issues,
                    code="MISSING_EMPLOYEE_DAY_SCHEDULE",
                    severity="ERROR",
                    category="STRUCTURE",
                    message=f"Missing day schedule for active employee {emp_id} on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )

    seen_allocs: Set[Tuple[str, date, str, str]] = set()
    for asg in solve_result.assignments:
        key = (asg.employee_id, asg.work_date)
        alloc_key = (asg.employee_id, asg.work_date, asg.brand_id, asg.process_id)
        if alloc_key in seen_allocs:
            _add_issue(
                issues,
                code="DUPLICATE_PROCESS_ALLOCATION",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Duplicate allocation {alloc_key}.",
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )
            continue
        seen_allocs.add(alloc_key)
        asg_by_ed.setdefault(key, []).append(asg)

        ds = schedule_map.get(key)
        if ds is None or ds.status != "WORK":
            _add_issue(
                issues,
                code="ASSIGNMENT_ON_NON_WORK_DAY",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Process allocation for {asg.employee_id} on {asg.work_date} has day status '{ds.status if ds else None}'.",
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )
        elif asg.shift_id != ds.shift_id:
            _add_issue(
                issues,
                code="ALLOCATION_SHIFT_MISMATCH",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Allocation shift '{asg.shift_id}' mismatches day shift '{ds.shift_id}' for {asg.employee_id} on {asg.work_date}.",
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                shift_id=asg.shift_id,
            )

    for (emp_id, d), ds in sorted(schedule_map.items()):
        if ds.status == "WORK" and not asg_by_ed.get((emp_id, d)):
            _add_issue(
                issues,
                code="WORK_DAY_WITH_ZERO_ALLOCATIONS",
                severity="ERROR",
                category="STRUCTURE",
                message=f"WORK day for {emp_id} on {d} has zero process allocations.",
                is_blocking=True,
                employee_id=emp_id,
                conflict_date=d,
            )

    return schedule_map, asg_by_ed, True


def _validate_eligibility_and_qualifications(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    employee_qualifications: Dict[str, Set[str]],
    issues: List[ValidationIssue],
) -> None:
    eff_map = _effective_assignments_lookup(data)
    for asg in solve_result.assignments:
        if asg.process_id not in employee_qualifications.get(asg.employee_id, set()):
            _add_issue(
                issues,
                code="UNQUALIFIED_PROCESS_ASSIGNMENT",
                severity="ERROR",
                category="QUALIFICATION",
                message=(
                    f"Employee {asg.employee_id} lacks active qualification for process '{asg.process_id}' "
                    f"assigned on {asg.work_date} ({asg.brand_id})."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )

        recs = eff_map.get((asg.employee_id, asg.work_date), {}).get((asg.brand_id, asg.process_id), [])
        if not recs:
            _add_issue(
                issues,
                code="INELIGIBLE_PROCESS_ASSIGNMENT",
                severity="ERROR",
                category="ELIGIBILITY",
                message=(
                    f"Employee {asg.employee_id} has no active assignment for ({asg.brand_id}, {asg.process_id}) "
                    f"on {asg.work_date}."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )
            continue

        role_set = {r.assignment_type for r in recs}
        expected_role = "PRIMARY" if "PRIMARY" in role_set else ("TEMPORARY" if "TEMPORARY" in role_set else "BACKUP")
        if asg.assignment_role not in VALID_ROLES or asg.assignment_role != expected_role or asg.is_backup != (expected_role == "BACKUP"):
            _add_issue(
                issues,
                code="INCONSISTENT_ASSIGNMENT_ROLE",
                severity="ERROR",
                category="ELIGIBILITY",
                message=(
                    f"Allocation ({asg.employee_id}, {asg.work_date}, {asg.brand_id}, {asg.process_id}) "
                    f"has role='{asg.assignment_role}' (is_backup={asg.is_backup}), expected '{expected_role}'."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )


def _is_process_open_independently(
    data: V2SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> bool:
    if brand_id not in data.brands or process_id not in data.processes:
        return False
    rules = [
        r for r in data.working_rules.get((brand_id, process_id), [])
        if r.effective_from <= d and (r.effective_to is None or r.effective_to >= d)
    ]
    if len(rules) != 1:
        return False
    rule = rules[0]
    if not rule.weekdays.get(d.weekday(), False):
        return False
    if data.is_public_holiday(d) and rule.public_holiday_policy != "WORK":
        return False
    return True


def _validate_calendars_and_coverage(
    data: V2SchedulingInputData,
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_ed: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    issues: List[ValidationIssue],
) -> None:
    staff_counts: Dict[Tuple[date, str, str], int] = {}
    for (emp_id, d), allocs in sorted(asg_by_ed.items()):
        for asg in allocs:
            if not _is_process_open_independently(data, asg.brand_id, asg.process_id, d):
                _add_issue(
                    issues,
                    code="ASSIGNMENT_ON_CLOSED_PROCESS",
                    severity="ERROR",
                    category="CALENDAR",
                    message=(
                        f"Employee {emp_id} assigned to closed process ({asg.brand_id}, {asg.process_id}) on {d}."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    brand_id=asg.brand_id,
                    process_id=asg.process_id,
                )
            staff_counts[(d, asg.brand_id, asg.process_id)] = (
                staff_counts.get((d, asg.brand_id, asg.process_id), 0) + 1
            )

    for (emp_id, d), ds in sorted(schedule_map.items()):
        if ds.status == "HOLIDAY" and not data.is_public_holiday(d):
            _add_issue(
                issues,
                code="HOLIDAY_ON_NON_HOLIDAY_DATE",
                severity="ERROR",
                category="CALENDAR",
                message=f"Employee {emp_id} marked HOLIDAY on non-holiday date {d}.",
                is_blocking=True,
                employee_id=emp_id,
                conflict_date=d,
            )

    for d in data.dates:
        for (bid, pid), covs in sorted(data.coverage_requirements.items()):
            if not _is_process_open_independently(data, bid, pid, d):
                continue
            matching = [
                c for c in covs
                if c.effective_from <= d and (c.effective_to is None or c.effective_to >= d)
            ]
            if len(matching) != 1:
                continue
            cov = matching[0]
            actual = staff_counts.get((d, bid, pid), 0)
            if actual < cov.minimum_staff:
                _add_issue(
                    issues,
                    code="COVERAGE_SHORTAGE_HEADCOUNT",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Coverage shortage on {d} for ({bid}, {pid}): required >= {cov.minimum_staff}, actual={actual}."
                    ),
                    is_blocking=True,
                    conflict_date=d,
                    brand_id=bid,
                    process_id=pid,
                    details={"required_min": cov.minimum_staff, "actual": actual},
                )
            if cov.maximum_staff is not None and actual > cov.maximum_staff:
                _add_issue(
                    issues,
                    code="COVERAGE_EXCESS_HEADCOUNT",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Coverage excess on {d} for ({bid}, {pid}): maximum_staff={cov.maximum_staff}, actual={actual}."
                    ),
                    is_blocking=True,
                    conflict_date=d,
                    brand_id=bid,
                    process_id=pid,
                    details={"maximum_staff": cov.maximum_staff, "actual": actual},
                )


def _validate_absences(
    data: V2SchedulingInputData,
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_ed: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    issues: List[ValidationIssue],
) -> None:
    for (emp_id, d), ds in sorted(schedule_map.items()):
        abs_rec = data.get_absence(emp_id, d)
        if abs_rec is not None:
            if ds.status != abs_rec.absence_type or asg_by_ed.get((emp_id, d)):
                _add_issue(
                    issues,
                    code="ABSENCE_VIOLATION",
                    severity="ERROR",
                    category="ABSENCE",
                    message=(
                        f"Employee {emp_id} has approved {abs_rec.absence_type} ({abs_rec.source_id}) on {d} "
                        f"but schedule status is '{ds.status}'."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
        elif ds.status in {"LEAVE", "COMP_OFF", "UNAVAILABLE"}:
            _add_issue(
                issues,
                code="UNEXPECTED_ABSENCE_STATUS",
                severity="ERROR",
                category="ABSENCE",
                message=f"Employee {emp_id} has status '{ds.status}' on {d} without an approved absence record.",
                is_blocking=True,
                employee_id=emp_id,
                conflict_date=d,
            )


def _validate_capacity_packing_rest_and_brands(
    data: V2SchedulingInputData,
    config: V2SolverConfig,
    prior_ctx: Dict[str, PriorMonthEmployeeContext],
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_ed: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    weeks: List[Tuple[int, int, List[date]]],
    verified_weekly_caps: Dict[Tuple[str, int, int], int],
    issues: List[ValidationIssue],
) -> None:
    brand_cap = _effective_brand_cap(config)
    ordered_dates = sorted(data.dates)

    for emp_id in sorted(data.employees.keys()):
        for d in ordered_dates:
            ds = schedule_map.get((emp_id, d))
            if ds is None or ds.status != "WORK":
                continue
            shift = data.shifts.get(ds.shift_id or "")
            if shift is None:
                continue

            allocs = asg_by_ed.get((emp_id, d), [])
            total_proc_mins = 0
            for asg in allocs:
                cov_entry = data.daily_coverage.get((asg.brand_id, asg.process_id, d))
                req_mins = int(round(cov_entry[2] * 60)) if cov_entry else asg.assigned_minutes
                total_proc_mins += req_mins
                if abs(round(asg.assigned_hours * 60) - req_mins) > 1 or (
                    asg.assigned_minutes > 0 and asg.assigned_minutes != req_mins
                ):
                    _add_issue(
                        issues,
                        code="WORKLOAD_HOURS_MISMATCH",
                        severity="ERROR",
                        category="CAPACITY",
                        message=(
                            f"Allocation minutes mismatch for {emp_id} on {d} ({asg.brand_id}/{asg.process_id}): "
                            f"reported={asg.assigned_hours}h, required={req_mins / 60:.2f}h."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d,
                    )

            if total_proc_mins > shift.net_work_minutes:
                _add_issue(
                    issues,
                    code="SHIFT_WORKLOAD_PACKING_EXCEEDED",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} on {d} assigned {total_proc_mins}m inside {shift.shift_id} "
                        f"({shift.net_work_minutes}m net)."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    shift_id=shift.shift_id,
                )

            cap_d = data.get_capacity(emp_id, d)
            if cap_d is None:
                _add_issue(
                    issues,
                    code="MISSING_EMPLOYEE_CAPACITY",
                    severity="ERROR",
                    category="CAPACITY",
                    message=f"No capacity configuration resolved for {emp_id} on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
            elif shift.net_work_minutes > int(round(cap_d.max_hours_per_day * 60)):
                _add_issue(
                    issues,
                    code="DAILY_CAPACITY_EXCEEDED",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} on {d} shift {shift.shift_id} ({shift.net_work_minutes}m net) "
                        f"exceeds daily capacity {cap_d.max_hours_per_day}h."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    shift_id=shift.shift_id,
                )

            if brand_cap is not None:
                distinct_brands = {a.brand_id for a in allocs}
                if len(distinct_brands) > brand_cap:
                    _add_issue(
                        issues,
                        code="BRAND_CAP_EXCEEDED",
                        severity="ERROR",
                        category="BRAND_LIMIT",
                        message=(
                            f"Employee {emp_id} worked {len(distinct_brands)} brands on {d}, exceeding limit {brand_cap}."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d,
                    )

        # Shift rest validation (Day 0 -> Day 1 and consecutive dates)
        if ordered_dates and emp_id in data.day_0_shifts:
            d1 = ordered_dates[0]
            ds1 = schedule_map.get((emp_id, d1))
            cap_d1 = data.get_capacity(emp_id, d1)
            if ds1 and ds1.status == "WORK" and ds1.shift_id and cap_d1 is not None:
                rest_hrs = data.get_rest_hours(data.day_0_shifts[emp_id].shift_id, ds1.shift_id)
                if round(rest_hrs * 60) < round(cap_d1.min_rest_hours_between_shifts * 60):
                    _add_issue(
                        issues,
                        code="INSUFFICIENT_SHIFT_REST_DAY_1",
                        severity="ERROR",
                        category="REST",
                        message=(
                            f"Employee {emp_id} rest {rest_hrs}h from Day 0 {data.day_0_shifts[emp_id].shift_id} "
                            f"to Day 1 {ds1.shift_id} < {cap_d1.min_rest_hours_between_shifts}h."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d1,
                    )

        for idx in range(1, len(ordered_dates)):
            d_prev = ordered_dates[idx - 1]
            d_curr = ordered_dates[idx]
            ds_p = schedule_map.get((emp_id, d_prev))
            ds_c = schedule_map.get((emp_id, d_curr))
            cap_c = data.get_capacity(emp_id, d_curr)
            if (
                ds_p and ds_c and ds_p.status == "WORK" and ds_c.status == "WORK"
                and ds_p.shift_id and ds_c.shift_id and cap_c is not None
            ):
                rest_hrs = data.get_rest_hours(ds_p.shift_id, ds_c.shift_id)
                if round(rest_hrs * 60) < round(cap_c.min_rest_hours_between_shifts * 60):
                    _add_issue(
                        issues,
                        code="INSUFFICIENT_SHIFT_REST",
                        severity="ERROR",
                        category="REST",
                        message=(
                            f"Employee {emp_id} rest {rest_hrs}h from {d_prev} ({ds_p.shift_id}) to "
                            f"{d_curr} ({ds_c.shift_id}) < {cap_c.min_rest_hours_between_shifts}h."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d_curr,
                    )

        # Weekly capacity validation
        ctx = prior_ctx.get(emp_id)

        def _wk_cap(d: date, _eid: str = emp_id) -> Optional[int]:
            c_d = data.get_capacity(_eid, d)
            return int(round(c_d.max_hours_per_week * 60)) if c_d is not None else None

        for idx, (yr, wk, wdates) in enumerate(weeks):
            has_hist = ctx is not None and ctx.has_published_history
            prior_days = ctx.boundary_week_prior_days if ctx is not None else 0
            prior_cap = ctx.boundary_week_prior_weekly_cap_minutes if ctx is not None else None
            wk_cap_mins, uses_hist = compute_weekly_capacity_limit_minutes(
                wdates,
                is_first_week=(idx == 0),
                has_published_history=has_hist,
                boundary_week_prior_days=prior_days,
                boundary_week_prior_weekly_cap_minutes=prior_cap,
                resolve_daily_weekly_cap_minutes=_wk_cap,
            )
            verified_weekly_caps[(emp_id, yr, wk)] = wk_cap_mins
            month_mins = 0
            for d in wdates:
                ds = schedule_map.get((emp_id, d))
                if ds and ds.status == "WORK" and ds.shift_id and ds.shift_id in data.shifts:
                    month_mins += data.shifts[ds.shift_id].net_work_minutes
            total_wk_mins = month_mins + (ctx.boundary_week_actual_work_minutes if (uses_hist and ctx) else 0)
            if total_wk_mins > wk_cap_mins:
                _add_issue(
                    issues,
                    code="WEEKLY_CAPACITY_EXCEEDED",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} week {yr}-W{wk:02d} worked {total_wk_mins}m > cap {wk_cap_mins}m."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=wdates[0],
                )


def _validate_weekly_offs_and_replacement_obligations(
    data: V2SchedulingInputData,
    config: V2SolverConfig,
    prior_ctx: Dict[str, PriorMonthEmployeeContext],
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_ed: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    solve_result: V2SolveResult,
    weeks: List[Tuple[int, int, List[date]]],
    issues: List[ValidationIssue],
) -> None:
    expected_rollovers: Set[Tuple[str, date]] = set()
    resolved_rep_dates_by_emp: Dict[str, Set[date]] = {}
    for req in solve_result.replacement_off_requirements:
        if req.status == "RESOLVED" and req.selected_replacement_date is not None:
            resolved_rep_dates_by_emp.setdefault(req.employee_id, set()).add(req.selected_replacement_date)

    ordered_dates = sorted(data.dates)

    for emp_id in sorted(data.employees.keys()):
        fixed_dates: Set[date] = set()
        emp_resolved_rep_dates = resolved_rep_dates_by_emp.get(emp_id, set())
        for d in ordered_dates:
            pol_d = _resolve_expected_policy_for_date(data, emp_id, d)
            ds = schedule_map.get((emp_id, d))
            if pol_d is None or ds is None:
                _add_issue(
                    issues,
                    code="UNRESOLVED_WEEKLY_OFF_POLICY",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=f"Could not uniquely resolve weekly-off policy for {emp_id} on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
                continue

            if pol_d.policy_type == "FIXED":
                if d.weekday() in pol_d.fixed_weekdays:
                    fixed_dates.add(d)
                    abs_rec = data.get_absence(emp_id, d)
                    if abs_rec is not None:
                        if ds.status != abs_rec.absence_type:
                            _add_issue(
                                issues,
                                code="FIXED_OFF_ABSENCE_MISMATCH",
                                severity="ERROR",
                                category="WEEKLY_OFF_POLICY",
                                message=f"Fixed off + absence for {emp_id} on {d} must keep status '{abs_rec.absence_type}'.",
                                is_blocking=True,
                                employee_id=emp_id,
                                conflict_date=d,
                            )
                    elif data.is_public_holiday(d):
                        if ds.status != "HOLIDAY":
                            _add_issue(
                                issues,
                                code="FIXED_OFF_HOLIDAY_MISMATCH",
                                severity="ERROR",
                                category="WEEKLY_OFF_POLICY",
                                message=f"Fixed off on public holiday {d} for {emp_id} must have status 'HOLIDAY' (got '{ds.status}').",
                                is_blocking=True,
                                employee_id=emp_id,
                                conflict_date=d,
                            )
                        elif config.holiday_on_fixed_off_policy == "COMPENSATORY_ROLLOVER":
                            expected_rollovers.add((emp_id, d))
                    elif ds.status != "WEEKLY_OFF":
                        _add_issue(
                            issues,
                            code="FIXED_WEEKLY_OFF_VIOLATED",
                            severity="ERROR",
                            category="WEEKLY_OFF_POLICY",
                            message=f"Fixed weekly off violated for {emp_id} on {d}: status='{ds.status}'.",
                            is_blocking=True,
                            employee_id=emp_id,
                            conflict_date=d,
                        )
                elif ds.status == "WEEKLY_OFF" and d not in emp_resolved_rep_dates:
                    _add_issue(
                        issues,
                        code="UNEXPECTED_OFF_ON_FIXED_POLICY",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=f"Employee {emp_id} on FIXED policy given WEEKLY_OFF on non-fixed day {d}.",
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d,
                    )

        # Weekly min/max validation for FLEXIBLE weeks
        ctx = prior_ctx.get(emp_id)
        for idx, (yr, wk, wdates) in enumerate(weeks):
            pols = [_resolve_expected_policy_for_date(data, emp_id, d) for d in wdates]
            flex_pols = [p for p in pols if p is not None and p.policy_type == "FLEXIBLE"]
            if not flex_pols:
                continue

            min_req = max(p.offs_per_week for p in flex_pols)
            max_allowed = max(p.effective_max_offs_per_week for p in flex_pols)
            is_complete = (
                len(wdates) == 7
                or (idx == 0 and ctx is not None and ctx.has_published_history and ctx.boundary_week_prior_days + len(wdates) == 7)
            )
            prior_offs = (
                ctx.boundary_week_actual_offs
                if (idx == 0 and ctx is not None and ctx.has_published_history)
                else 0
            )
            fixed_unpreempted = sum(
                1 for d in wdates
                if d in fixed_dates and data.get_absence(emp_id, d) is None and not data.is_public_holiday(d)
            )
            fixed_preempted = sum(
                1 for d in wdates
                if d in fixed_dates and (data.get_absence(emp_id, d) is not None or data.is_public_holiday(d))
            )
            flex_non_absent_count = sum(
                1 for d, p in zip(wdates, pols)
                if p is not None and p.policy_type == "FLEXIBLE" and data.get_absence(emp_id, d) is None
            )
            actual_offs = prior_offs + sum(
                1 for d in wdates if schedule_map.get((emp_id, d)) and schedule_map[(emp_id, d)].status == "WEEKLY_OFF"
            )

            week_resolved = sum(1 for d in wdates if d in emp_resolved_rep_dates)
            eff_max = max(fixed_unpreempted + prior_offs, max_allowed) + week_resolved
            if is_complete:
                eff_min = min(max(0, min_req - fixed_preempted), fixed_unpreempted + prior_offs + flex_non_absent_count)
                eff_max = max(eff_min, eff_max) + week_resolved
                if actual_offs < eff_min:
                    _add_issue(
                        issues,
                        code="WEEKLY_OFF_MINIMUM_SHORTFALL",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=f"Employee {emp_id} week {yr}-W{wk:02d} has {actual_offs} weekly offs < minimum {eff_min}.",
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=wdates[0],
                    )
            if actual_offs > eff_max:
                _add_issue(
                    issues,
                    code="WEEKLY_OFF_MAXIMUM_EXCEEDED",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=f"Employee {emp_id} week {yr}-W{wk:02d} has {actual_offs} weekly offs > maximum {eff_max}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=wdates[0],
                )

    # Replacement-off obligation checks (never auto-approved comp-offs)
    carried_expected: Set[Tuple[str, date]] = set()
    for emp_id, ctx in prior_ctx.items():
        for ob in ctx.carried_pending_replacement_offs:
            if ob.status == "PENDING_MANAGER_SELECTION":
                carried_expected.add((emp_id, ob.holiday_date))
    all_expected = expected_rollovers | carried_expected

    seen_rep: Dict[Tuple[str, date], ProposedReplacementOffRequirement] = {}
    for req in solve_result.replacement_off_requirements:
        key = (req.employee_id, req.holiday_date)
        if req.auto_approved_comp_off or req.status not in {"PENDING_MANAGER_SELECTION", "RESOLVED"}:
            _add_issue(
                issues,
                code="AUTO_APPROVED_REPLACEMENT_OFF_PROHIBITED",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=(
                    f"Replacement-off obligation for {req.employee_id} ({req.holiday_date}) must not auto-approve "
                    f"comp-offs (status={req.status}, auto_approved={req.auto_approved_comp_off})."
                ),
                is_blocking=True,
                employee_id=req.employee_id,
                conflict_date=req.holiday_date,
            )
            continue
        if key in seen_rep:
            _add_issue(
                issues,
                code="DUPLICATE_REPLACEMENT_OFF_REQUIREMENT",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=f"Duplicate replacement-off requirement for {req.employee_id} on {req.holiday_date}.",
                is_blocking=True,
                employee_id=req.employee_id,
                conflict_date=req.holiday_date,
            )
            continue
        seen_rep[key] = req
        if req.status == "RESOLVED":
            sel = req.selected_replacement_date
            ds_sel = schedule_map.get((req.employee_id, sel)) if sel else None
            if sel is None or sel < req.holiday_date or ds_sel is None or ds_sel.status != "WEEKLY_OFF" or asg_by_ed.get((req.employee_id, sel)):
                _add_issue(
                    issues,
                    code="INVALID_RESOLVED_REPLACEMENT_OFF",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=f"Resolved replacement-off {req.employee_id} ({req.holiday_date} -> {sel}) has invalid target schedule.",
                    is_blocking=True,
                    employee_id=req.employee_id,
                    conflict_date=sel or req.holiday_date,
                )

    for key in sorted(all_expected - set(seen_rep.keys())):
        _add_issue(
            issues,
            code="MISSING_REPLACEMENT_OFF_REQUIREMENT",
            severity="ERROR",
            category="WEEKLY_OFF_POLICY",
            message=f"Missing replacement-off obligation for {key[0]} on fixed-off public holiday {key[1]}.",
            is_blocking=True,
            employee_id=key[0],
            conflict_date=key[1],
        )


def _validate_and_recompute_preferences(
    data: V2SchedulingInputData,
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_ed: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    solve_result: V2SolveResult,
    issues: List[ValidationIssue],
) -> List[V2PreferenceOutcome]:
    """Independently compute true PREFERRED_OFF satisfaction and verify solver reporting."""
    alloc_pairs: Dict[Tuple[str, date], List[Tuple[str, str]]] = {
        k: [(a.brand_id, a.process_id) for a in v] for k, v in asg_by_ed.items()
    }
    verified: List[V2PreferenceOutcome] = []
    for pref in data.weekly_off_preferences:
        sat_dates: List[date] = []
        miss_dates: List[date] = []
        reasons: Dict[str, str] = {}
        for td in pref.target_dates:
            ds = schedule_map.get((pref.employee_id, td))
            st = ds.status if ds else "UNSCHEDULED"
            if st == "WEEKLY_OFF":
                sat_dates.append(td)
            else:
                miss_dates.append(td)
                reasons[td.isoformat()] = _classify_unsatisfied_preference_reason(
                    data, pref.employee_id, td, st, alloc_pairs.get((pref.employee_id, td), [])
                )
        verified.append(
            V2PreferenceOutcome(
                preference_id=pref.preference_id,
                employee_id=pref.employee_id,
                weekday=pref.weekday,
                specific_date=pref.specific_date,
                weight=pref.weight,
                target_dates=list(pref.target_dates),
                satisfied_dates=sat_dates,
                missed_dates=miss_dates,
                satisfied=(len(miss_dates) == 0),
                unsatisfied_reasons=reasons,
            )
        )

    reported_map = {p.preference_id: p for p in solve_result.preference_outcomes}
    verified_map = {p.preference_id: p for p in verified}
    if set(reported_map.keys()) != set(verified_map.keys()):
        _add_issue(
            issues,
            code="INCORRECT_PREFERENCE_REPORTING",
            severity="ERROR",
            category="PREFERENCE",
            message=(
                f"Reported preference IDs {sorted(reported_map.keys())} do not match expected "
                f"{sorted(verified_map.keys())}."
            ),
            is_blocking=True,
        )
        return verified

    for pid, ver in sorted(verified_map.items()):
        rep = reported_map[pid]
        if (
            rep.satisfied != ver.satisfied
            or sorted(rep.satisfied_dates) != sorted(ver.satisfied_dates)
            or sorted(rep.missed_dates) != sorted(ver.missed_dates)
            or any(not rep.unsatisfied_reasons.get(md.isoformat()) for md in ver.missed_dates)
        ):
            _add_issue(
                issues,
                code="INCORRECT_PREFERENCE_REPORTING",
                severity="ERROR",
                category="PREFERENCE",
                message=(
                    f"Reported preference outcome for '{pid}' ({rep.employee_id}) mismatches true schedule "
                    f"(reported satisfied={rep.satisfied}, actual satisfied={ver.satisfied})."
                ),
                is_blocking=True,
                employee_id=ver.employee_id,
            )

    return verified


def validate_v2_roster_solution(
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    config: Optional[V2SolverConfig] = None,
    *,
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
    employee_qualifications: Optional[Dict[str, Set[str]]] = None,
) -> V2ValidationResult:
    """Independently validate a V2SolveResult against raw V2 scheduling input data."""
    cfg = config or V2SolverConfig(mode=solve_result.mode)
    prior_ctx = prior_month_context or {}
    quals = employee_qualifications if employee_qualifications is not None else data.employee_qualifications

    issues: List[ValidationIssue] = []
    weeks = group_dates_by_iso_week(data.dates)
    verified_caps: Dict[Tuple[str, int, int], int] = {}

    schedule_map, asg_by_ed, has_schedule = _validate_structure(data, solve_result, issues)
    verified_prefs: List[V2PreferenceOutcome] = []

    if has_schedule:
        _validate_eligibility_and_qualifications(data, solve_result, quals, issues)
        _validate_calendars_and_coverage(data, schedule_map, asg_by_ed, issues)
        _validate_absences(data, schedule_map, asg_by_ed, issues)
        _validate_capacity_packing_rest_and_brands(
            data, cfg, prior_ctx, schedule_map, asg_by_ed, weeks, verified_caps, issues
        )
        _validate_weekly_offs_and_replacement_obligations(
            data, cfg, prior_ctx, schedule_map, asg_by_ed, solve_result, weeks, issues
        )
        verified_prefs = _validate_and_recompute_preferences(
            data, schedule_map, asg_by_ed, solve_result, issues
        )

    # Historical cold-start & partial-boundary informational disclosures (zero fabrication)
    historical_codes = {
        "HISTORICAL_REST_DATA_MISSING",
        "HISTORICAL_CAPACITY_DATA_MISSING",
        "PARTIAL_HISTORICAL_REST_DATA_MISSING",
        "PARTIAL_HISTORICAL_CAPACITY_DATA_MISSING",
    }
    for w in data.warnings:
        if w.code in historical_codes:
            _add_issue(
                issues,
                code=w.code,
                severity=w.severity,
                category="HISTORICAL",
                message=w.message,
                is_blocking=False,
            )

    if (
        data.dates
        and data.start_date.weekday() > 0
        and data.published_prior_run_id is not None
        and not any(i.code in {"HISTORICAL_CAPACITY_DATA_MISSING", "PARTIAL_HISTORICAL_CAPACITY_DATA_MISSING"} for i in issues)
    ):
        missing_cap_emps = sorted(
            eid for eid in data.employees
            if not (prior_ctx.get(eid) and prior_ctx[eid].has_published_history)
        )
        if missing_cap_emps:
            sample = ", ".join(missing_cap_emps[:5])
            suffix = f" (+{len(missing_cap_emps) - 5} more)" if len(missing_cap_emps) > 5 else ""
            _add_issue(
                issues,
                code="PARTIAL_HISTORICAL_CAPACITY_DATA_MISSING",
                severity="WARNING",
                category="HISTORICAL",
                message=(
                    f"Boundary-week prior-month history is unavailable for {len(missing_cap_emps)} active "
                    f"employee(s) ({sample}{suffix}); opening-week capacity/weekly-off compliance could not "
                    "be verified across prior-month days."
                ),
                is_blocking=False,
            )

    if solve_result.mode == "DIAGNOSTIC":
        _add_issue(
            issues,
            code="DIAGNOSTIC_MODE_NON_PUBLISHABLE",
            severity="WARNING",
            category="MODE",
            message="DIAGNOSTIC rosters are never publishable.",
            is_blocking=False,
        )

    issue_codes = {i.code for i in issues}
    has_partial_missing = bool(
        {"PARTIAL_HISTORICAL_REST_DATA_MISSING", "PARTIAL_HISTORICAL_CAPACITY_DATA_MISSING"} & issue_codes
    )
    has_cold_start_missing = bool(
        {"HISTORICAL_REST_DATA_MISSING", "HISTORICAL_CAPACITY_DATA_MISSING"} & issue_codes
    )
    if has_partial_missing or (data.published_prior_run_id is not None and bool(data.missing_day_0_employees)):
        historical_status = "PARTIAL_MISSING"
    elif has_cold_start_missing:
        historical_status = "COLD_START_MISSING"
    else:
        historical_status = "COMPLETE"

    has_missing_history = (historical_status != "COMPLETE")
    error_count = sum(1 for i in issues if i.is_blocking)
    warning_count = sum(1 for i in issues if not i.is_blocking and i.severity == "WARNING")
    info_count = sum(1 for i in issues if not i.is_blocking and i.severity == "INFO")

    is_valid = error_count == 0 and solve_result.has_solution and solve_result.status in _SOLUTION_STATUSES
    is_publishable = is_valid and solve_result.mode == "STRICT" and historical_status == "COMPLETE"

    if not is_valid:
        val_status = "FAILED"
        reason = f"Independent V2 validation failed with {error_count} blocking error(s); roster is not publishable."
    elif solve_result.mode == "DIAGNOSTIC":
        val_status = "PASSED_WITH_WARNINGS"
        reason = "DIAGNOSTIC mode rosters are never publishable, even when zero shortages occur."
    elif historical_status == "PARTIAL_MISSING":
        val_status = "PASSED_WITH_WARNINGS"
        reason = (
            "Independent V2 validation passed current-month STRICT rules with warnings, but publishing is blocked "
            "because previous-month history is partially missing for active employees."
        )
    elif historical_status == "COLD_START_MISSING":
        val_status = "PASSED_WITH_WARNINGS"
        reason = (
            "Independent V2 validation passed current-month STRICT rules with warnings (cold start: previous-month "
            "roster does not exist; boundary checks could not be verified). Publishing requires an explicit, "
            "auditable ADMIN or OPERATIONS_MANAGER acknowledgement."
        )
    elif warning_count > 0:
        val_status = "PASSED_WITH_WARNINGS"
        reason = "Independent V2 validation passed for STRICT roster (with non-blocking warnings); eligible for publishing."
    else:
        val_status = "PASSED"
        reason = "Independent V2 validation passed cleanly for STRICT roster; eligible for publishing."

    return V2ValidationResult(
        is_valid=is_valid,
        is_publishable=is_publishable,
        validation_status=val_status,
        mode=solve_result.mode,
        error_count=error_count,
        warning_count=warning_count,
        info_count=info_count,
        publishability_reason=reason,
        historical_status=historical_status,
        issues=issues,
        verified_preference_outcomes=verified_prefs,
        verified_weekly_capacity_limits_minutes=verified_caps,
    )
