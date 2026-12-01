"""V2 Pre-Solver Configuration Validator (Step 1).

Validates loaded ``V2SchedulingInputData`` structures cleanly without mutating
inputs or modifying database state:
- Blocks genuinely broken configuration (missing master entities, overlapping
  effective-dated records, invalid weekly-off quotas/fixed days, invalid
  coverage bounds or missing coverage/rules, invalid shift durations).
- Emits non-blocking warnings/info for operational risks (unqualified
  assignments excluded at load time, cold-start disclosures, weekly-off
  preference collisions with fixed offs/holidays, or tight supply margins),
  allowing STRICT CP-SAT or DIAGNOSTIC execution to evaluate feasibility cleanly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.solver_v2.data_loader import V2SchedulingInputData, WeeklyOffPolicyData


VALID_POLICY_TYPES = {"FIXED", "FLEXIBLE"}
VALID_ASSIGNMENT_TYPES = {"PRIMARY", "BACKUP", "TEMPORARY"}
VALID_HOLIDAY_POLICIES = {"WORK", "CLOSED"}


@dataclass
class ValidationIssue:
    code: str
    severity: str  # 'ERROR' (blocking), 'WARNING' (non-blocking), 'INFO' (non-blocking)
    category: str
    message: str
    is_blocking: bool
    employee_id: Optional[str] = None
    conflict_date: Optional[date] = None
    brand_id: Optional[str] = None
    process_id: Optional[str] = None
    shift_id: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


@dataclass
class PreSolverValidationResult:
    is_valid: bool
    can_solve: bool
    issues: List[ValidationIssue] = field(default_factory=list)

    @property
    def blocking_errors(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.is_blocking]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [i for i in self.issues if not i.is_blocking]

    @property
    def error_codes(self) -> Set[str]:
        return {i.code for i in self.issues if i.is_blocking}

    @property
    def warning_codes(self) -> Set[str]:
        return {i.code for i in self.issues if not i.is_blocking}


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


def _intervals_overlap_in_window(
    s1: Optional[date],
    e1: Optional[date],
    s2: Optional[date],
    e2: Optional[date],
    window_start: date,
    window_end: date,
) -> Optional[Tuple[date, date]]:
    eff_s1 = max(s1, window_start) if s1 is not None else window_start
    eff_e1 = min(e1, window_end) if e1 is not None else window_end
    eff_s2 = max(s2, window_start) if s2 is not None else window_start
    eff_e2 = min(e2, window_end) if e2 is not None else window_end
    if eff_s1 > eff_e1 or eff_s2 > eff_e2:
        return None
    overlap_start = max(eff_s1, eff_s2)
    overlap_end = min(eff_e1, eff_e2)
    return (overlap_start, overlap_end) if overlap_start <= overlap_end else None


def _propagate_loader_warnings(data: V2SchedulingInputData, issues: List[ValidationIssue]) -> None:
    for w in data.warnings:
        is_blocking = w.severity == "ERROR"
        _add_issue(
            issues,
            code=w.code,
            severity=w.severity,
            category="DATA_LOADER",
            message=w.message,
            is_blocking=is_blocking,
            employee_id=w.employee_id,
            conflict_date=w.conflict_date,
            brand_id=w.brand_id,
            process_id=w.process_id,
        )


def _validate_master_collections_and_shifts(data: V2SchedulingInputData, issues: List[ValidationIssue]) -> None:
    if not data.dates:
        _add_issue(
            issues,
            code="EMPTY_SCHEDULING_PERIOD",
            severity="ERROR",
            category="PERIOD",
            message="Scheduling period contains zero dates.",
            is_blocking=True,
        )
    if not data.employees:
        _add_issue(
            issues,
            code="NO_ACTIVE_EMPLOYEES",
            severity="ERROR",
            category="MASTER_DATA",
            message="No active employees found for scheduling.",
            is_blocking=True,
        )
    if not data.brands:
        _add_issue(
            issues,
            code="NO_ACTIVE_BRANDS",
            severity="ERROR",
            category="MASTER_DATA",
            message="No active brands found for scheduling.",
            is_blocking=True,
        )
    if not data.processes:
        _add_issue(
            issues,
            code="NO_ACTIVE_PROCESSES",
            severity="ERROR",
            category="MASTER_DATA",
            message="No active processes found for scheduling.",
            is_blocking=True,
        )
    if not data.shifts:
        _add_issue(
            issues,
            code="NO_ACTIVE_SHIFTS",
            severity="ERROR",
            category="SHIFT",
            message="No active shifts configured.",
            is_blocking=True,
        )

    for shift_id, s in sorted(data.shifts.items()):
        if s.start_time == s.end_time or s.gross_duration_minutes <= 0 or s.gross_duration_minutes > 24 * 60:
            _add_issue(
                issues,
                code="INVALID_SHIFT_DURATION",
                severity="ERROR",
                category="SHIFT",
                message=f"Shift '{shift_id}' has invalid duration ({s.start_time} -> {s.end_time}).",
                is_blocking=True,
                shift_id=shift_id,
            )
        elif s.break_minutes < 0 or s.break_minutes >= s.gross_duration_minutes:
            _add_issue(
                issues,
                code="INVALID_SHIFT_BREAK_DURATION",
                severity="ERROR",
                category="SHIFT",
                message=f"Shift '{shift_id}' has invalid break_minutes={s.break_minutes}.",
                is_blocking=True,
                shift_id=shift_id,
            )


def _validate_capacities(data: V2SchedulingInputData, issues: List[ValidationIssue]) -> None:
    max_shift_net = max((s.net_work_minutes for s in data.shifts.values()), default=0)
    min_shift_net = min((s.net_work_minutes for s in data.shifts.values()), default=0)

    for emp_id in sorted(data.employees.keys()):
        recs = data.capacity_records.get(emp_id, [])
        for i in range(len(recs)):
            c = recs[i]
            if c.effective_from is not None and c.effective_to is not None and c.effective_from > c.effective_to:
                _add_issue(
                    issues,
                    code="INVALID_CAPACITY_EFFECTIVE_RANGE",
                    severity="ERROR",
                    category="EFFECTIVE_DATE",
                    message=f"Capacity '{c.capacity_id}' for {emp_id} has effective_from > effective_to.",
                    is_blocking=True,
                    employee_id=emp_id,
                )
            for j in range(i + 1, len(recs)):
                overlap = _intervals_overlap_in_window(
                    c.effective_from, c.effective_to,
                    recs[j].effective_from, recs[j].effective_to,
                    data.start_date, data.end_date,
                )
                if overlap is not None:
                    _add_issue(
                        issues,
                        code="OVERLAPPING_EMPLOYEE_CAPACITY",
                        severity="ERROR",
                        category="CAPACITY",
                        message=(
                            f"Employee {emp_id} has overlapping capacity records '{c.capacity_id}' and "
                            f"'{recs[j].capacity_id}' ({overlap[0]}..{overlap[1]})."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=overlap[0],
                    )

        for d in data.dates:
            cap = data.get_capacity(emp_id, d)
            if cap is None:
                _add_issue(
                    issues,
                    code="UNRESOLVED_EMPLOYEE_CAPACITY_ON_DATE",
                    severity="ERROR",
                    category="CAPACITY",
                    message=f"Employee {emp_id} has an effective-date gap in capacity on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
                break
            if cap.max_hours_per_day <= 0 or cap.max_hours_per_week <= 0 or cap.min_rest_hours_between_shifts < 0:
                _add_issue(
                    issues,
                    code="INVALID_EMPLOYEE_CAPACITY",
                    severity="ERROR",
                    category="CAPACITY",
                    message=f"Employee {emp_id} capacity values must be positive on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
                break
            if min_shift_net > 0 and round(cap.max_hours_per_day * 60) < min_shift_net:
                _add_issue(
                    issues,
                    code="CAPACITY_BELOW_SHORTEST_SHIFT",
                    severity="WARNING",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} max_hours_per_day={cap.max_hours_per_day}h is smaller than "
                        f"the shortest shift ({min_shift_net / 60:.2f}h); employee cannot be scheduled on {d}."
                    ),
                    is_blocking=False,
                    employee_id=emp_id,
                    conflict_date=d,
                )
                break
            if max_shift_net > 0 and cap.max_hours_per_day > cap.max_hours_per_week:
                _add_issue(
                    issues,
                    code="DAILY_CAPACITY_EXCEEDS_WEEKLY",
                    severity="ERROR",
                    category="CAPACITY",
                    message=f"Employee {emp_id} daily capacity exceeds weekly capacity on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
                break


def _validate_weekly_off_policy_object(pol: WeeklyOffPolicyData, emp_id: str, issues: List[ValidationIssue]) -> bool:
    ok = True
    if pol.policy_type not in VALID_POLICY_TYPES:
        _add_issue(
            issues,
            code="INVALID_WEEKLY_OFF_POLICY_TYPE",
            severity="ERROR",
            category="WEEKLY_OFF_POLICY",
            message=f"Employee {emp_id} has unsupported policy_type '{pol.policy_type}'.",
            is_blocking=True,
            employee_id=emp_id,
        )
        return False

    if pol.offs_per_week < 0 or pol.offs_per_week > 7:
        _add_issue(
            issues,
            code="INVALID_WEEKLY_OFF_QUOTA",
            severity="ERROR",
            category="WEEKLY_OFF_POLICY",
            message=f"Employee {emp_id} offs_per_week={pol.offs_per_week} must be in 0..7.",
            is_blocking=True,
            employee_id=emp_id,
        )
        ok = False

    eff_max = pol.effective_max_offs_per_week
    if eff_max < pol.offs_per_week or eff_max > 7:
        _add_issue(
            issues,
            code="INVALID_WEEKLY_OFF_MAX_BOUND",
            severity="ERROR",
            category="WEEKLY_OFF_POLICY",
            message=(
                f"Employee {emp_id} effective max_offs_per_week={eff_max} must satisfy "
                f"offs_per_week ({pol.offs_per_week}) <= max <= 7."
            ),
            is_blocking=True,
            employee_id=emp_id,
        )
        ok = False

    if pol.policy_type == "FIXED":
        invalid_wd = [w for w in pol.fixed_weekdays if w < 0 or w > 6]
        if invalid_wd:
            _add_issue(
                issues,
                code="INVALID_FIXED_WEEKLY_OFF_WEEKDAY",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=f"Employee {emp_id} fixed weekdays contain invalid values {invalid_wd}.",
                is_blocking=True,
                employee_id=emp_id,
            )
            ok = False
        if len(pol.fixed_weekdays) != len(set(pol.fixed_weekdays)):
            _add_issue(
                issues,
                code="DUPLICATE_FIXED_WEEKLY_OFF_DAYS",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=f"Employee {emp_id} fixed weekdays contain duplicates: {pol.fixed_weekdays}.",
                is_blocking=True,
                employee_id=emp_id,
            )
            ok = False
        if len(pol.fixed_weekdays) != pol.offs_per_week:
            _add_issue(
                issues,
                code="POLICY_MISMATCH_FIXED_DAYS_COUNT",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=(
                    f"Employee {emp_id} has offs_per_week={pol.offs_per_week} but "
                    f"{len(pol.fixed_weekdays)} fixed weekdays ({pol.fixed_weekdays})."
                ),
                is_blocking=True,
                employee_id=emp_id,
            )
            ok = False
    elif pol.fixed_weekdays:
        _add_issue(
            issues,
            code="UNEXPECTED_FIXED_DAYS_ON_FLEXIBLE_POLICY",
            severity="WARNING",
            category="WEEKLY_OFF_POLICY",
            message=f"Employee {emp_id} has FLEXIBLE policy with unused fixed_weekdays={pol.fixed_weekdays}.",
            is_blocking=False,
            employee_id=emp_id,
        )
    return ok


def _validate_weekly_offs(data: V2SchedulingInputData, issues: List[ValidationIssue]) -> None:
    dfl = data.scheduling_defaults
    if (
        dfl.default_weekly_off_policy_type not in VALID_POLICY_TYPES
        or dfl.default_min_offs_per_week < 0
        or dfl.default_max_offs_per_week < dfl.default_min_offs_per_week
        or dfl.default_max_offs_per_week > 7
    ):
        _add_issue(
            issues,
            code="INVALID_SCHEDULING_DEFAULTS",
            severity="ERROR",
            category="WEEKLY_OFF_POLICY",
            message="Global scheduling_defaults configuration is invalid.",
            is_blocking=True,
        )

    for emp_id in sorted(data.employees.keys()):
        recs = data.weekly_off_policy_records.get(emp_id, [])
        for i in range(len(recs)):
            p = recs[i]
            if p.effective_from is not None and p.effective_to is not None and p.effective_from > p.effective_to:
                _add_issue(
                    issues,
                    code="INVALID_POLICY_EFFECTIVE_RANGE",
                    severity="ERROR",
                    category="EFFECTIVE_DATE",
                    message=f"Weekly-off policy '{p.policy_id}' for {emp_id} has effective_from > effective_to.",
                    is_blocking=True,
                    employee_id=emp_id,
                )
            _validate_weekly_off_policy_object(p, emp_id, issues)
            for j in range(i + 1, len(recs)):
                overlap = _intervals_overlap_in_window(
                    p.effective_from, p.effective_to,
                    recs[j].effective_from, recs[j].effective_to,
                    data.start_date, data.end_date,
                )
                if overlap is not None:
                    _add_issue(
                        issues,
                        code="OVERLAPPING_WEEKLY_OFF_POLICIES",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} has overlapping weekly_off_policies '{p.policy_id}' and "
                            f"'{recs[j].policy_id}' ({overlap[0]}..{overlap[1]})."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=overlap[0],
                    )

        # Check informational overlaps on resolved daily policies (inherited or explicit)
        for d in data.dates:
            pol_d = data.get_weekly_off_policy(emp_id, d)
            if pol_d is None:
                _add_issue(
                    issues,
                    code="MISSING_WEEKLY_OFF_POLICY",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=f"Employee {emp_id} has no resolved weekly-off policy on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
                break
            if pol_d.policy_type == "FIXED" and d.weekday() in pol_d.fixed_weekdays:
                if data.get_absence(emp_id, d) is not None:
                    _add_issue(
                        issues,
                        code="FIXED_OFF_ABSORBED_BY_ABSENCE",
                        severity="INFO",
                        category="WEEKLY_OFF_POLICY",
                        message=f"Employee {emp_id} fixed weekly off on {d} coincides with approved absence.",
                        is_blocking=False,
                        employee_id=emp_id,
                        conflict_date=d,
                    )
                elif data.is_public_holiday(d):
                    _add_issue(
                        issues,
                        code="HOLIDAY_ON_FIXED_WEEKLY_OFF",
                        severity="INFO",
                        category="WEEKLY_OFF_POLICY",
                        message=f"Employee {emp_id} fixed weekly off on {d} coincides with public holiday.",
                        is_blocking=False,
                        employee_id=emp_id,
                        conflict_date=d,
                    )


def _validate_working_rules_and_coverage(data: V2SchedulingInputData, issues: List[ValidationIssue]) -> None:
    if not data.working_rules:
        _add_issue(
            issues,
            code="MISSING_WORKING_RULES",
            severity="ERROR",
            category="WORKING_RULE",
            message="No active process_working_rules found for period.",
            is_blocking=True,
        )
    if not data.coverage_requirements:
        _add_issue(
            issues,
            code="MISSING_COVERAGE_REQUIREMENTS",
            severity="ERROR",
            category="COVERAGE",
            message="No active coverage_requirements found for period.",
            is_blocking=True,
        )

    for (bid, pid), rules in sorted(data.working_rules.items()):
        if bid not in data.brands or pid not in data.processes:
            _add_issue(
                issues,
                code="INVALID_WORKING_RULE_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=f"Working rule references unknown/inactive ({bid}, {pid}).",
                is_blocking=True,
                brand_id=bid,
                process_id=pid,
            )
        for i in range(len(rules)):
            r = rules[i]
            if r.public_holiday_policy not in VALID_HOLIDAY_POLICIES:
                _add_issue(
                    issues,
                    code="INVALID_HOLIDAY_POLICY",
                    severity="ERROR",
                    category="WORKING_RULE",
                    message=f"Working rule '{r.working_rule_id}' has invalid policy '{r.public_holiday_policy}'.",
                    is_blocking=True,
                    brand_id=bid,
                    process_id=pid,
                )
            for j in range(i + 1, len(rules)):
                ov = _intervals_overlap_in_window(
                    r.effective_from, r.effective_to,
                    rules[j].effective_from, rules[j].effective_to,
                    data.start_date, data.end_date,
                )
                if ov is not None:
                    _add_issue(
                        issues,
                        code="OVERLAPPING_WORKING_RULES",
                        severity="ERROR",
                        category="WORKING_RULE",
                        message=f"Overlapping process_working_rules for ({bid}, {pid}) starting {ov[0]}.",
                        is_blocking=True,
                        brand_id=bid,
                        process_id=pid,
                        conflict_date=ov[0],
                    )

    for (bid, pid), covs in sorted(data.coverage_requirements.items()):
        if bid not in data.brands or pid not in data.processes:
            _add_issue(
                issues,
                code="INVALID_COVERAGE_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=f"Coverage requirement references unknown/inactive ({bid}, {pid}).",
                is_blocking=True,
                brand_id=bid,
                process_id=pid,
            )
        for i in range(len(covs)):
            c = covs[i]
            if c.minimum_staff < 0 or (c.maximum_staff is not None and c.maximum_staff < c.minimum_staff):
                _add_issue(
                    issues,
                    code="INVALID_COVERAGE_STAFF_BOUNDS",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Coverage '{c.coverage_requirement_id}' for ({bid}, {pid}) has invalid staff bounds "
                        f"min={c.minimum_staff}, max={c.maximum_staff}."
                    ),
                    is_blocking=True,
                    brand_id=bid,
                    process_id=pid,
                )
            if c.required_hours_per_employee < 0:
                _add_issue(
                    issues,
                    code="INVALID_COVERAGE_HOURS",
                    severity="ERROR",
                    category="COVERAGE",
                    message=f"Coverage '{c.coverage_requirement_id}' has negative hours {c.required_hours_per_employee}.",
                    is_blocking=True,
                    brand_id=bid,
                    process_id=pid,
                )
            for j in range(i + 1, len(covs)):
                ov = _intervals_overlap_in_window(
                    c.effective_from, c.effective_to,
                    covs[j].effective_from, covs[j].effective_to,
                    data.start_date, data.end_date,
                )
                if ov is not None:
                    _add_issue(
                        issues,
                        code="OVERLAPPING_COVERAGE_REQUIREMENTS",
                        severity="ERROR",
                        category="COVERAGE",
                        message=f"Overlapping coverage_requirements for ({bid}, {pid}) starting {ov[0]}.",
                        is_blocking=True,
                        brand_id=bid,
                        process_id=pid,
                        conflict_date=ov[0],
                    )

    # Ensure every operating (brand, process, date) has matching daily_coverage and warn if supply=0
    for d in data.dates:
        for bid, pid in sorted(data.operating_processes.get(d, set())):
            cov = data.daily_coverage.get((bid, pid, d))
            if cov is None:
                _add_issue(
                    issues,
                    code="MISSING_COVERAGE_FOR_OPERATING_PROCESS",
                    severity="ERROR",
                    category="COVERAGE",
                    message=f"Operating process ({bid}, {pid}) on {d} has no active coverage_requirement.",
                    is_blocking=True,
                    brand_id=bid,
                    process_id=pid,
                    conflict_date=d,
                )
                continue
            min_staff = cov[0]
            if min_staff > 0:
                avail_count = sum(
                    1
                    for emp_id in data.employees
                    if (bid, pid) in data.daily_eligibility.get((emp_id, d), set())
                    and data.get_absence(emp_id, d) is None
                )
                if avail_count < min_staff:
                    _add_issue(
                        issues,
                        code="PRE_SOLVE_STAFF_SHORTFALL_DETECTED",
                        severity="WARNING",
                        category="COVERAGE",
                        message=(
                            f"On {d}, ({bid}, {pid}) requires minimum_staff={min_staff} but only "
                            f"{avail_count} qualified/assigned non-absent employee(s) are available."
                        ),
                        is_blocking=False,
                        brand_id=bid,
                        process_id=pid,
                        conflict_date=d,
                        details={"required": min_staff, "available": avail_count},
                    )


def _validate_assignments_and_preferences(data: V2SchedulingInputData, issues: List[ValidationIssue]) -> None:
    for asg in data.assignments:
        if asg.assignment_type not in VALID_ASSIGNMENT_TYPES:
            _add_issue(
                issues,
                code="INVALID_ASSIGNMENT_TYPE",
                severity="ERROR",
                category="ASSIGNMENT",
                message=f"Assignment '{asg.assignment_id}' has unsupported type '{asg.assignment_type}'.",
                is_blocking=True,
                employee_id=asg.employee_id,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )

    for pref in data.weekly_off_preferences:
        if pref.employee_id not in data.employees:
            _add_issue(
                issues,
                code="INVALID_PREFERENCE_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=f"Preference '{pref.preference_id}' references unknown employee '{pref.employee_id}'.",
                is_blocking=True,
                employee_id=pref.employee_id,
            )
            continue
        if pref.weekday is None and pref.specific_date is None:
            _add_issue(
                issues,
                code="INVALID_WEEKLY_OFF_PREFERENCE",
                severity="WARNING",
                category="PREFERENCE",
                message=f"Preference '{pref.preference_id}' for {pref.employee_id} has neither weekday nor specific_date.",
                is_blocking=False,
                employee_id=pref.employee_id,
            )
        elif pref.weekday is not None and (pref.weekday < 0 or pref.weekday > 6):
            _add_issue(
                issues,
                code="INVALID_PREFERENCE_WEEKDAY",
                severity="WARNING",
                category="PREFERENCE",
                message=f"Preference '{pref.preference_id}' has invalid weekday={pref.weekday}.",
                is_blocking=False,
                employee_id=pref.employee_id,
            )


def validate_v2_scheduling_data(data: V2SchedulingInputData) -> PreSolverValidationResult:
    """Validate loaded V2 scheduling inputs cleanly prior to CP-SAT model construction."""
    issues: List[ValidationIssue] = []

    _propagate_loader_warnings(data, issues)
    _validate_master_collections_and_shifts(data, issues)
    _validate_capacities(data, issues)
    _validate_weekly_offs(data, issues)
    _validate_working_rules_and_coverage(data, issues)
    _validate_assignments_and_preferences(data, issues)

    has_blocking = any(i.is_blocking for i in issues)
    return PreSolverValidationResult(
        is_valid=(not has_blocking),
        can_solve=(not has_blocking),
        issues=issues,
    )
