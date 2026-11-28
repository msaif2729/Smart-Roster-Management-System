"""Independent Post-Solve Roster Validator for DataStraw Smart Roster (Module 3 Step 6).

Independently verifies a generated roster (`RosterSolveResult`) directly against
original loaded business configuration (`SchedulingInputData`), `ModelConfig`,
and optional `PriorMonthEmployeeContext` / active `employee_qualifications` without
trusting CP-SAT solver statuses or reusing CP-SAT constraint objects.

Key Guarantees:
- Never trusts `solve_result.status` or `solve_result.solver_feasible` as proof of
  validity; independently recalculates eligibility, operating calendars, staffing
  headcount, absences, weekly-off rules/ledger, daily & weekly capacity, shift rest,
  multi-brand caps, process workload packing, replacement-off obligations, and
  historical disclosures.
- Any hard-constraint violation yields `is_valid = False` and `is_publishable = False`.
- DIAGNOSTIC mode results are ALWAYS marked `is_publishable = False`, even when
  zero coverage shortages occur.
- Pending holiday-on-fixed-off replacement obligations must remain
  `PENDING_MANAGER_SELECTION` (`auto_approved_comp_off = False`).
- Performs zero database writes, API calls, or publishing mutations.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.solver.capacity_utils import (
    compute_weekly_capacity_limit_minutes,
    group_dates_by_iso_week,
)
from app.solver.data_loader import (
    AbsenceRecord,
    AssignmentData,
    CapacityData,
    CoverageRequirementData,
    SchedulingInputData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
)
from app.solver.lexicographic_solver import (
    ExtractedDaySchedule,
    ExtractedProcessAssignment,
    RosterSolveResult,
)
from app.solver.model_builder import (
    EmployeeWeeklyOffLedger,
    ModelConfig,
    PriorMonthEmployeeContext,
    ProposedReplacementOffRequirement,
    WeeklyOffWeekBreakdown,
)
from app.solver.pre_solver_validator import ValidationIssue, _add_issue


# =============================================================================
# CONSTANTS & RESULT STRUCTURE
# =============================================================================

VALID_ROSTER_DAY_STATUSES = {
    "WORK",
    "WEEKLY_OFF",
    "LEAVE",
    "COMP_OFF",
    "HOLIDAY",
    "UNAVAILABLE",
    "UNSCHEDULED",
}

_SOLUTION_STATUSES = {"OPTIMAL", "FEASIBLE"}


@dataclass
class IndependentValidationResult:
    """Structured output returned by Step 6 independent roster validation."""

    is_valid: bool
    is_publishable: bool
    validation_status: str  # PASSED, PASSED_WITH_WARNINGS, FAILED
    mode: str
    error_count: int
    warning_count: int
    info_count: int = 0
    publishability_reason: str = ""
    issues: List[ValidationIssue] = field(default_factory=list)
    verified_weekly_off_ledgers: Dict[str, EmployeeWeeklyOffLedger] = field(default_factory=dict)
    verified_weekly_capacity_limits_minutes: Dict[Tuple[str, int, int], int] = field(default_factory=dict)

    @property
    def blocking_errors(self) -> List[ValidationIssue]:
        """Return all blocking hard-constraint validation errors."""
        return [i for i in self.issues if i.is_blocking]

    @property
    def warnings(self) -> List[ValidationIssue]:
        """Return all non-blocking WARNING and INFO findings."""
        return [i for i in self.issues if not i.is_blocking]

    @property
    def error_codes(self) -> Set[str]:
        """Return set of distinct blocking error codes."""
        return {i.code for i in self.issues if i.is_blocking}

    @property
    def warning_codes(self) -> Set[str]:
        """Return set of distinct non-blocking warning/info codes."""
        return {i.code for i in self.issues if not i.is_blocking}

    def get_issues_by_code(self, code: str) -> List[ValidationIssue]:
        """Return all validation issues matching a given stable code."""
        return [i for i in self.issues if i.code == code]


# =============================================================================
# INDEPENDENT RAW-DATA LOOKUP HELPERS (NO SOLVER VARIABLE REUSE)
# =============================================================================

def _group_dates_by_iso_week(dates: List[date]) -> List[Tuple[int, int, List[date]]]:
    """Group scheduling dates chronologically by Monday-Sunday ISO week."""
    return group_dates_by_iso_week(dates)


def _resolve_capacity_on_date(data: SchedulingInputData, emp_id: str, d: date) -> Optional[CapacityData]:
    """Independently resolve the unique active capacity record effective on date d."""
    records = data.capacity_records.get(emp_id)
    if records:
        matches = [
            c for c in records
            if (c.effective_from is None or c.effective_from <= d)
            and (c.effective_to is None or c.effective_to >= d)
        ]
        return matches[0] if len(matches) == 1 else None
    if (emp_id, d) in data.daily_capacity:
        return data.daily_capacity[(emp_id, d)]
    cap = data.capacities.get(emp_id)
    if cap is not None:
        if (cap.effective_from is None or cap.effective_from <= d) and (
            cap.effective_to is None or cap.effective_to >= d
        ):
            return cap
    return None


def _resolve_policy_on_date(data: SchedulingInputData, emp_id: str, d: date) -> Optional[WeeklyOffPolicyData]:
    """Independently resolve the unique active weekly-off policy effective on date d."""
    records = data.weekly_off_policy_records.get(emp_id)
    if records:
        matches = [
            p for p in records
            if (p.effective_from is None or p.effective_from <= d)
            and (p.effective_to is None or p.effective_to >= d)
        ]
        if len(matches) == 1:
            return matches[0]
        return None
    if (emp_id, d) in data.daily_weekly_off_policy:
        return data.daily_weekly_off_policy[(emp_id, d)]
    pol = data.weekly_off_policies.get(emp_id)
    if pol is not None:
        if (pol.effective_from is None or pol.effective_from <= d) and (
            pol.effective_to is None or pol.effective_to >= d
        ):
            return pol
    return None


def _resolve_working_rule_on_date(
    data: SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> Optional[WorkingRuleData]:
    """Independently resolve active working rule for (brand_id, process_id) on date d."""
    for rule in data.working_rules.get((brand_id, process_id), []):
        if rule.effective_from <= d and (rule.effective_to is None or rule.effective_to >= d):
            return rule
    return None


def _resolve_coverage_on_date(
    data: SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> Optional[CoverageRequirementData]:
    """Independently resolve active coverage requirement for (brand_id, process_id) on date d."""
    for req in data.coverage_requirements.get((brand_id, process_id), []):
        if req.effective_from <= d and (req.effective_to is None or req.effective_to >= d):
            return req
    return None


def _is_process_operating_independently(
    data: SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> bool:
    """Independently determine whether (brand_id, process_id) operates on date d."""
    if brand_id not in data.brands or not data.brands[brand_id].active:
        return False
    if process_id not in data.processes or not data.processes[process_id].active:
        return False
    rule = _resolve_working_rule_on_date(data, brand_id, process_id, d)
    if rule is None:
        return False
    is_weekday_open = bool(rule.weekdays.get(d.weekday(), False))
    if not is_weekday_open:
        return False
    if d in data.public_holidays:
        return rule.public_holiday_policy == "WORK"
    return True


def _effective_assignments_map(
    data: SchedulingInputData,
) -> Tuple[Dict[Tuple[str, date], Dict[Tuple[str, str], List[AssignmentData]]], Dict[str, Set[str]]]:
    """Build independent (emp_id, date) -> {(brand_id, process_id): [AssignmentData]} map."""
    by_emp_date: Dict[Tuple[str, date], Dict[Tuple[str, str], List[AssignmentData]]] = {}
    date_set = set(data.dates)
    for asgn in data.assignments:
        if not asgn.is_active:
            continue
        if (
            asgn.employee_id not in data.employees
            or asgn.brand_id not in data.brands
            or asgn.process_id not in data.processes
        ):
            continue
        for d in date_set:
            if asgn.valid_from <= d and (asgn.valid_to is None or asgn.valid_to >= d):
                emp_map = by_emp_date.setdefault((asgn.employee_id, d), {})
                emp_map.setdefault((asgn.brand_id, asgn.process_id), []).append(asgn)

    # Also surface any invalid assignments explicitly
    invalid_map: Dict[str, Set[str]] = {}
    for asgn in data.invalid_assignments:
        invalid_map.setdefault(asgn.employee_id, set()).add(asgn.assignment_id)
    return by_emp_date, invalid_map


# =============================================================================
# INDEPENDENT VALIDATION MODULES
# =============================================================================

def _validate_structural_integrity(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    issues: List[ValidationIssue],
) -> Tuple[
    Dict[Tuple[str, date], ExtractedDaySchedule],
    Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    bool,
]:
    """Validate day_schedules and assignments completeness, uniqueness, and cross-consistency."""
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule] = {}
    asg_by_emp_date: Dict[Tuple[str, date], List[ExtractedProcessAssignment]] = {}

    if not solve_result.has_solution or solve_result.status not in _SOLUTION_STATUSES:
        _add_issue(
            issues,
            code="NO_VALID_ROSTER_SOLUTION",
            severity="ERROR",
            category="SOLVER_STATUS",
            message=(
                f"Roster solve result has status '{solve_result.status}' (has_solution={solve_result.has_solution}) "
                "and does not contain a feasible roster solution."
            ),
            is_blocking=True,
        )
        return schedule_map, asg_by_emp_date, False

    valid_dates = set(data.dates)

    # 1. Day schedules indexing, duplicate & reference checks
    for ds in solve_result.day_schedules:
        key = (ds.employee_id, ds.work_date)
        if ds.employee_id not in data.employees or ds.work_date not in valid_dates:
            _add_issue(
                issues,
                code="INVALID_DAY_SCHEDULE_REFERENCE",
                severity="ERROR",
                category="ROSTER_STRUCTURE",
                message=(
                    f"Day schedule references unknown employee '{ds.employee_id}' or out-of-period date '{ds.work_date}'."
                ),
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
            )
            continue

        if key in schedule_map:
            _add_issue(
                issues,
                code="DUPLICATE_DAY_SCHEDULE",
                severity="ERROR",
                category="ROSTER_STRUCTURE",
                message=f"Duplicate day schedule found for employee {ds.employee_id} on {ds.work_date}.",
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
            )
            continue

        if ds.status not in VALID_ROSTER_DAY_STATUSES:
            _add_issue(
                issues,
                code="INVALID_DAY_SCHEDULE_STATUS",
                severity="ERROR",
                category="ROSTER_STRUCTURE",
                message=(
                    f"Day schedule for {ds.employee_id} on {ds.work_date} has invalid status '{ds.status}'."
                ),
                is_blocking=True,
                employee_id=ds.employee_id,
                conflict_date=ds.work_date,
            )

        schedule_map[key] = ds

    for emp_id in sorted(data.employees.keys()):
        for d in data.dates:
            if (emp_id, d) not in schedule_map:
                _add_issue(
                    issues,
                    code="MISSING_DAY_SCHEDULE",
                    severity="ERROR",
                    category="ROSTER_STRUCTURE",
                    message=f"Missing day schedule record for employee {emp_id} on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )

    # 2. Process assignments indexing, duplicate & shift checks
    seen_asg_keys: Set[Tuple[str, date, str, str]] = set()
    for asg in solve_result.assignments:
        invalid_refs = []
        if asg.employee_id not in data.employees:
            invalid_refs.append(f"employee_id={asg.employee_id}")
        if asg.work_date not in valid_dates:
            invalid_refs.append(f"work_date={asg.work_date}")
        if asg.brand_id not in data.brands or not data.brands[asg.brand_id].active:
            invalid_refs.append(f"brand_id={asg.brand_id}")
        if asg.process_id not in data.processes or not data.processes[asg.process_id].active:
            invalid_refs.append(f"process_id={asg.process_id}")
        if not asg.shift_id or asg.shift_id not in data.shifts or not data.shifts[asg.shift_id].is_active:
            invalid_refs.append(f"shift_id={asg.shift_id}")

        if invalid_refs:
            _add_issue(
                issues,
                code="INVALID_ASSIGNMENT_TARGET",
                severity="ERROR",
                category="ROSTER_STRUCTURE",
                message=(
                    f"Roster assignment references invalid or inactive target ({', '.join(invalid_refs)})."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
                shift_id=asg.shift_id,
            )

        asg_key = (asg.employee_id, asg.work_date, asg.brand_id, asg.process_id)
        if asg_key in seen_asg_keys:
            _add_issue(
                issues,
                code="DUPLICATE_PROCESS_ASSIGNMENT",
                severity="ERROR",
                category="ROSTER_STRUCTURE",
                message=(
                    f"Duplicate assignment for employee {asg.employee_id} on {asg.work_date} "
                    f"to ({asg.brand_id}, {asg.process_id})."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )
            continue
        seen_asg_keys.add(asg_key)
        asg_by_emp_date.setdefault((asg.employee_id, asg.work_date), []).append(asg)

    # 3. Cross-check WORK/non-WORK status vs shifts & assignments
    for (emp_id, d), ds in sorted(schedule_map.items()):
        day_asgs = asg_by_emp_date.get((emp_id, d), [])
        if ds.status == "WORK":
            if not ds.shift_id or ds.shift_id not in data.shifts or not data.shifts[ds.shift_id].is_active:
                _add_issue(
                    issues,
                    code="MISSING_OR_INVALID_SHIFT_ON_WORK_DAY",
                    severity="ERROR",
                    category="ROSTER_STRUCTURE",
                    message=(
                        f"Employee {emp_id} has status 'WORK' on {d} with missing or inactive shift '{ds.shift_id}'."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    shift_id=ds.shift_id,
                )
            if not day_asgs:
                _add_issue(
                    issues,
                    code="WORK_DAY_WITHOUT_PROCESS_ASSIGNMENTS",
                    severity="ERROR",
                    category="ROSTER_STRUCTURE",
                    message=f"Employee {emp_id} has status 'WORK' on {d} but zero active process assignments.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
            for asg in day_asgs:
                if ds.shift_id and asg.shift_id != ds.shift_id:
                    _add_issue(
                        issues,
                        code="ASSIGNMENT_SHIFT_MISMATCH",
                        severity="ERROR",
                        category="ROSTER_STRUCTURE",
                        message=(
                            f"Employee {emp_id} on {d} has day schedule shift '{ds.shift_id}' "
                            f"but assignment to ({asg.brand_id}, {asg.process_id}) uses shift '{asg.shift_id}'."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d,
                        brand_id=asg.brand_id,
                        process_id=asg.process_id,
                        shift_id=asg.shift_id,
                    )
        else:
            if ds.shift_id is not None:
                _add_issue(
                    issues,
                    code="NON_WORK_DAY_HAS_SHIFT",
                    severity="ERROR",
                    category="ROSTER_STRUCTURE",
                    message=(
                        f"Employee {emp_id} has non-WORK status '{ds.status}' on {d} but carries shift '{ds.shift_id}'."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    shift_id=ds.shift_id,
                )
            if day_asgs:
                _add_issue(
                    issues,
                    code="ASSIGNMENT_ON_NON_WORK_DAY",
                    severity="ERROR",
                    category="ROSTER_STRUCTURE",
                    message=(
                        f"Employee {emp_id} has non-WORK status '{ds.status}' on {d} "
                        f"but received {len(day_asgs)} process assignment(s)."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )

    for (emp_id, d), day_asgs in sorted(asg_by_emp_date.items()):
        if (emp_id, d) in schedule_map:
            continue
        if emp_id in data.employees and d in valid_dates:
            for asg in day_asgs:
                _add_issue(
                    issues,
                    code="ASSIGNMENT_WITHOUT_WORK_SCHEDULE",
                    severity="ERROR",
                    category="ROSTER_STRUCTURE",
                    message=(
                        f"Process assignment for {emp_id} on {d} ({asg.brand_id}/{asg.process_id}) "
                        "has no matching day schedule."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    brand_id=asg.brand_id,
                    process_id=asg.process_id,
                )

    return schedule_map, asg_by_emp_date, True


def _validate_eligibility_and_qualifications(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    employee_qualifications: Optional[Dict[str, Set[str]]],
    issues: List[ValidationIssue],
) -> None:
    """Independently verify active date-filtered assignments, roles, and process qualifications."""
    eff_map, _ = _effective_assignments_map(data)
    resolved_qual = employee_qualifications
    if resolved_qual is None:
        resolved_qual = getattr(data, "employee_qualifications", None)

    for asg in solve_result.assignments:
        # Validate explicit role snapshot independently from master assignment lookup
        if asg.assignment_role is None:
            _add_issue(
                issues,
                code="MISSING_ASSIGNMENT_ROLE_SNAPSHOT",
                severity="ERROR",
                category="ELIGIBILITY",
                message=(
                    f"Assignment for employee {asg.employee_id} to ({asg.brand_id}, {asg.process_id}) "
                    f"on {asg.work_date} is missing a persisted assignment_role snapshot "
                    "('PRIMARY', 'BACKUP', or 'TEMPORARY')."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )
        elif asg.assignment_role not in {"PRIMARY", "BACKUP", "TEMPORARY"}:
            _add_issue(
                issues,
                code="INVALID_ASSIGNMENT_ROLE",
                severity="ERROR",
                category="ELIGIBILITY",
                message=(
                    f"Assignment for employee {asg.employee_id} to ({asg.brand_id}, {asg.process_id}) "
                    f"on {asg.work_date} has unsupported assignment_role '{asg.assignment_role}' "
                    "(must be 'PRIMARY', 'BACKUP', or 'TEMPORARY')."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )
        elif (asg.assignment_role == "BACKUP") != asg.is_backup:
            _add_issue(
                issues,
                code="INCONSISTENT_ASSIGNMENT_ROLE",
                severity="ERROR",
                category="ELIGIBILITY",
                message=(
                    f"Assignment for employee {asg.employee_id} to ({asg.brand_id}, {asg.process_id}) "
                    f"on {asg.work_date} has conflicting assignment_role='{asg.assignment_role}' "
                    f"and is_backup={asg.is_backup}."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )

        emp_asg_map = eff_map.get((asg.employee_id, asg.work_date), {})
        matching_recs = emp_asg_map.get((asg.brand_id, asg.process_id), [])
        if not matching_recs:
            _add_issue(
                issues,
                code="INELIGIBLE_PROCESS_ASSIGNMENT",
                severity="ERROR",
                category="ELIGIBILITY",
                message=(
                    f"Employee {asg.employee_id} is not actively assigned/eligible for "
                    f"({asg.brand_id}, {asg.process_id}) on {asg.work_date}."
                ),
                is_blocking=True,
                employee_id=asg.employee_id,
                conflict_date=asg.work_date,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
            )
        else:
            if any(rec.is_backup for rec in matching_recs):
                expected_role = "BACKUP"
            elif any(rec.assignment_type == "TEMPORARY" for rec in matching_recs):
                expected_role = "TEMPORARY"
            else:
                expected_role = "PRIMARY"
            expected_backup = (expected_role == "BACKUP")
            if asg.is_backup != expected_backup or (
                asg.assignment_role in {"PRIMARY", "BACKUP", "TEMPORARY"} and asg.assignment_role != expected_role
            ):
                _add_issue(
                    issues,
                    code="INCONSISTENT_ASSIGNMENT_ROLE",
                    severity="ERROR",
                    category="ELIGIBILITY",
                    message=(
                        f"Employee {asg.employee_id} assignment to ({asg.brand_id}, {asg.process_id}) "
                        f"on {asg.work_date} has role '{asg.assignment_role}' (is_backup={asg.is_backup}), "
                        f"expected '{expected_role}' (expected_backup={expected_backup})."
                    ),
                    is_blocking=True,
                    employee_id=asg.employee_id,
                    conflict_date=asg.work_date,
                    brand_id=asg.brand_id,
                    process_id=asg.process_id,
                )

        if resolved_qual is not None:
            emp_quals = resolved_qual.get(asg.employee_id, set())
            if asg.process_id not in emp_quals:
                _add_issue(
                    issues,
                    code="UNQUALIFIED_PROCESS_ASSIGNMENT",
                    severity="ERROR",
                    category="QUALIFICATION",
                    message=(
                        f"Employee {asg.employee_id} lacks an active qualification for process "
                        f"'{asg.process_id}' assigned on {asg.work_date} (brand {asg.brand_id})."
                    ),
                    is_blocking=True,
                    employee_id=asg.employee_id,
                    conflict_date=asg.work_date,
                    brand_id=asg.brand_id,
                    process_id=asg.process_id,
                )


def _validate_calendars_and_holidays(
    data: SchedulingInputData,
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_emp_date: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    issues: List[ValidationIssue],
) -> None:
    """Validate operating calendar rules (including holiday closures) and H10 holiday status bounds."""
    for (emp_id, d), day_asgs in sorted(asg_by_emp_date.items()):
        for asg in day_asgs:
            if not _is_process_operating_independently(data, asg.brand_id, asg.process_id, d):
                _add_issue(
                    issues,
                    code="ASSIGNMENT_ON_CLOSED_PROCESS",
                    severity="ERROR",
                    category="CALENDAR",
                    message=(
                        f"Employee {emp_id} assigned to ({asg.brand_id}, {asg.process_id}) on {d}, "
                        "when the process is closed by working rules or public holiday policy."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    brand_id=asg.brand_id,
                    process_id=asg.process_id,
                )

    for (emp_id, d), ds in sorted(schedule_map.items()):
        if ds.status == "HOLIDAY" and d not in data.public_holidays:
            _add_issue(
                issues,
                code="HOLIDAY_STATUS_ON_NON_HOLIDAY",
                severity="ERROR",
                category="HOLIDAY",
                message=f"Employee {emp_id} has status 'HOLIDAY' on non-holiday date {d}.",
                is_blocking=True,
                employee_id=emp_id,
                conflict_date=d,
            )


def _validate_staffing_coverage(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    asg_by_emp_date: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    issues: List[ValidationIssue],
) -> None:
    """Independently recalculate distinct assigned headcount per operating (brand, process, date)."""
    # Build distinct employee sets per (brand_id, process_id, date) to prevent duplicate counting
    assigned_staff_map: Dict[Tuple[str, str, date], Set[str]] = {}
    for (emp_id, d), day_asgs in asg_by_emp_date.items():
        for asg in day_asgs:
            assigned_staff_map.setdefault((asg.brand_id, asg.process_id, d), set()).add(emp_id)

    reported_shortages = {
        (s.brand_id, s.process_id, s.work_date): s
        for s in solve_result.coverage_shortages
    }

    all_bps = sorted(set(data.working_rules.keys()) | set(data.coverage_requirements.keys()))
    actual_shortage_keys: Set[Tuple[str, str, date]] = set()

    for d in data.dates:
        for brand_id, process_id in all_bps:
            if not _is_process_operating_independently(data, brand_id, process_id, d):
                continue
            cov_req = _resolve_coverage_on_date(data, brand_id, process_id, d)
            if cov_req is None:
                _add_issue(
                    issues,
                    code="MISSING_COVERAGE_REQUIREMENT_ON_DATE",
                    severity="ERROR",
                    category="COVERAGE",
                    message=f"Operating process ({brand_id}, {process_id}) on {d} has no effective coverage rule.",
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    conflict_date=d,
                )
                continue

            assigned_count = len(assigned_staff_map.get((brand_id, process_id, d), set()))
            if assigned_count < cov_req.minimum_staff:
                shortfall = cov_req.minimum_staff - assigned_count
                actual_shortage_keys.add((brand_id, process_id, d))
                _add_issue(
                    issues,
                    code="COVERAGE_UNDERSTAFFED",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Understaffing for ({brand_id}, {process_id}) on {d}: "
                        f"assigned {assigned_count} < required minimum {cov_req.minimum_staff} (short by {shortfall})."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    conflict_date=d,
                    details={
                        "required_min_staff": cov_req.minimum_staff,
                        "assigned_staff": assigned_count,
                        "shortage_headcount": shortfall,
                    },
                )
                if solve_result.mode == "DIAGNOSTIC":
                    rep = reported_shortages.get((brand_id, process_id, d))
                    if rep is None or rep.shortage_headcount != shortfall or rep.assigned_staff != assigned_count:
                        _add_issue(
                            issues,
                            code="DIAGNOSTIC_SHORTAGE_MISMATCH",
                            severity="ERROR",
                            category="COVERAGE",
                            message=(
                                f"Diagnostic shortage report mismatch for ({brand_id}, {process_id}) on {d}: "
                                f"recalculated shortage={shortfall}, reported={rep.shortage_headcount if rep else None}."
                            ),
                            is_blocking=True,
                            brand_id=brand_id,
                            process_id=process_id,
                            conflict_date=d,
                        )

            if cov_req.maximum_staff is not None and assigned_count > cov_req.maximum_staff:
                _add_issue(
                    issues,
                    code="COVERAGE_OVERSTAFFED",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Overstaffing for ({brand_id}, {process_id}) on {d}: "
                        f"assigned {assigned_count} > maximum_staff {cov_req.maximum_staff}."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    conflict_date=d,
                    details={
                        "maximum_staff": cov_req.maximum_staff,
                        "assigned_staff": assigned_count,
                    },
                )

    for key, rep in sorted(reported_shortages.items()):
        if key not in actual_shortage_keys:
            _add_issue(
                issues,
                code="SPURIOUS_SHORTAGE_REPORTED",
                severity="ERROR",
                category="COVERAGE",
                message=(
                    f"Solver reported shortage of {rep.shortage_headcount} for ({rep.brand_id}, {rep.process_id}) "
                    f"on {rep.work_date}, but actual staffing meets minimum requirements."
                ),
                is_blocking=True,
                brand_id=rep.brand_id,
                process_id=rep.process_id,
                conflict_date=rep.work_date,
            )


def _validate_absences(
    data: SchedulingInputData,
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_emp_date: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    issues: List[ValidationIssue],
) -> None:
    """Validate approved leaves, approved comp-offs, and declared unavailability strictly."""
    for (emp_id, d), abs_rec in sorted(data.absences.items()):
        if emp_id not in data.employees or d not in set(data.dates):
            continue
        ds = schedule_map.get((emp_id, d))
        if ds is not None and ds.status != abs_rec.absence_type:
            _add_issue(
                issues,
                code="ABSENCE_CONSTRAINT_VIOLATION",
                severity="ERROR",
                category="ABSENCE",
                message=(
                    f"Employee {emp_id} has approved/active {abs_rec.absence_type} ({abs_rec.source_id}) on {d}, "
                    f"but roster recorded status '{ds.status}'."
                ),
                is_blocking=True,
                employee_id=emp_id,
                conflict_date=d,
                details={"expected_status": abs_rec.absence_type, "actual_status": ds.status},
            )
        if asg_by_emp_date.get((emp_id, d)):
            _add_issue(
                issues,
                code="WORK_ON_ABSENCE_DAY",
                severity="ERROR",
                category="ABSENCE",
                message=(
                    f"Employee {emp_id} has {abs_rec.absence_type} ({abs_rec.source_id}) on {d} "
                    "but was assigned process work."
                ),
                is_blocking=True,
                employee_id=emp_id,
                conflict_date=d,
            )

    for (emp_id, d), ds in sorted(schedule_map.items()):
        if ds.status in {"LEAVE", "COMP_OFF", "UNAVAILABLE"}:
            abs_rec = data.absences.get((emp_id, d))
            if abs_rec is None or abs_rec.absence_type != ds.status:
                _add_issue(
                    issues,
                    code="UNSUBSTANTIATED_ABSENCE_STATUS",
                    severity="ERROR",
                    category="ABSENCE",
                    message=(
                        f"Employee {emp_id} has roster status '{ds.status}' on {d} without a matching "
                        "approved leave/comp-off or availability record."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )


def _validate_weekly_offs_and_ledger(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    model_config: ModelConfig,
    prior_context: Dict[str, PriorMonthEmployeeContext],
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    weeks: List[Tuple[int, int, List[date]]],
    issues: List[ValidationIssue],
) -> Tuple[Dict[str, EmployeeWeeklyOffLedger], Dict[Tuple[str, date], str]]:
    """Independently verify H8 fixed-off precedence, H7 cumulative entitlement ledger, and rollover obligations."""
    verified_ledgers: Dict[str, EmployeeWeeklyOffLedger] = {}
    expected_rollovers: Dict[Tuple[str, date], str] = {}  # (emp_id, holiday_date) -> reason
    rep_reqs_by_emp_holiday: Dict[Tuple[str, date], ProposedReplacementOffRequirement] = {
        (req.employee_id, req.holiday_date): req
        for req in solve_result.replacement_off_requirements
    }

    for emp_id in sorted(data.employees.keys()):
        fixed_absorbed_dates: Set[date] = set()
        fixed_holiday_pending_dates: Set[date] = set()
        fixed_off_dates: Set[date] = set()
        resolved_replacement_dates: Set[date] = {
            req.selected_replacement_date
            for req in solve_result.replacement_off_requirements
            if req.employee_id == emp_id
            and req.status == "RESOLVED"
            and req.selected_replacement_date is not None
            and data.start_date <= req.selected_replacement_date <= data.end_date
        }

        for d in data.dates:
            pol_d = _resolve_policy_on_date(data, emp_id, d)
            if pol_d is None:
                _add_issue(
                    issues,
                    code="MISSING_WEEKLY_OFF_POLICY_FOR_DATE",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=f"No unambiguous weekly-off policy found for employee {emp_id} on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
                continue

            ds = schedule_map.get((emp_id, d))
            if pol_d.policy_type == "FIXED":
                if d.weekday() in set(pol_d.fixed_weekdays):
                    fixed_off_dates.add(d)
                    abs_rec = data.get_absence(emp_id, d)
                    if abs_rec is not None:
                        fixed_absorbed_dates.add(d)
                        expected_status = abs_rec.absence_type
                    elif d in data.public_holidays:
                        expected_status = "HOLIDAY"
                        if model_config.holiday_on_fixed_off_policy == "COMPENSATORY_ROLLOVER":
                            fixed_holiday_pending_dates.add(d)
                            expected_rollovers[(emp_id, d)] = "PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF"
                        else:
                            fixed_absorbed_dates.add(d)
                    else:
                        expected_status = "WEEKLY_OFF"

                    if ds is not None and ds.status != expected_status:
                        _add_issue(
                            issues,
                            code="FIXED_WEEKLY_OFF_VIOLATION",
                            severity="ERROR",
                            category="WEEKLY_OFF_POLICY",
                            message=(
                                f"Fixed weekly-off precedence violation for employee {emp_id} on {d}: "
                                f"expected '{expected_status}', got '{ds.status}'."
                            ),
                            is_blocking=True,
                            employee_id=emp_id,
                            conflict_date=d,
                        )
                elif ds is not None and ds.status == "WEEKLY_OFF" and d not in resolved_replacement_dates:
                    _add_issue(
                        issues,
                        code="UNEXPECTED_OFF_ON_FIXED_POLICY",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} on FIXED policy received 'WEEKLY_OFF' on non-fixed day {d}."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d,
                    )

        # Independent H7 unified cumulative weekly-off ledger calculation
        ctx = prior_context.get(emp_id)
        carried_pending_count = 0
        if ctx is not None:
            for ob in ctx.carried_pending_replacement_offs:
                if ob.employee_id != emp_id:
                    _add_issue(
                        issues,
                        code="INVALID_PRIOR_OBLIGATION_OWNER",
                        severity="ERROR",
                        category="HISTORICAL",
                        message=(
                            f"PriorMonthEmployeeContext for '{emp_id}' contains carried obligation "
                            f"belonging to '{ob.employee_id}'."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                    )
                    continue
                if ob.status == "PENDING_MANAGER_SELECTION":
                    expected_rollovers[(emp_id, ob.holiday_date)] = ob.reason
                    curr_req = rep_reqs_by_emp_holiday.get((emp_id, ob.holiday_date))
                    if curr_req is None or curr_req.status != "RESOLVED":
                        carried_pending_count += 1
                elif ob.status == "RESOLVED":
                    expected_rollovers[(emp_id, ob.holiday_date)] = ob.reason

        prior_cf_7 = ctx.carry_forward_sevenths if ctx is not None else 0
        prior_boundary_accrual_7 = (
            ctx.boundary_week_prior_accrual_sevenths
            if (ctx is not None and ctx.has_published_history)
            else 0
        )
        prior_boundary_actual_offs = (
            ctx.boundary_week_actual_offs
            if (ctx is not None and ctx.has_published_history)
            else 0
        )

        running_gross_7 = prior_cf_7
        prev_cum_offs = 0
        current_period_accrual_7 = 0
        total_fixed_absorbed = 0
        current_pending_replacements = 0
        weekly_breakdowns: List[WeeklyOffWeekBreakdown] = []

        for idx, (iso_year, iso_week, week_dates) in enumerate(weeks):
            week_accrual_7 = 0
            week_non_absent_flexible = 0
            week_fixed_count = 0
            week_fixed_absorbed = 0
            week_pending_replacements = 0
            week_fixed_resolved_origin = 0
            has_flexible = False

            for d in week_dates:
                pol_d = _resolve_policy_on_date(data, emp_id, d)
                if pol_d is None:
                    continue
                week_accrual_7 += pol_d.offs_per_week
                if d in fixed_off_dates:
                    week_fixed_count += 1
                    if d in fixed_absorbed_dates:
                        week_fixed_absorbed += 1
                    elif d in fixed_holiday_pending_dates:
                        req_d = rep_reqs_by_emp_holiday.get((emp_id, d))
                        if req_d is not None and req_d.status == "RESOLVED":
                            week_fixed_resolved_origin += 1
                        else:
                            week_pending_replacements += 1
                elif pol_d.policy_type == "FLEXIBLE":
                    has_flexible = True
                    if data.get_absence(emp_id, d) is None:
                        week_non_absent_flexible += 1

            current_period_accrual_7 += week_accrual_7
            total_fixed_absorbed += week_fixed_absorbed
            current_pending_replacements += week_pending_replacements

            is_complete_week = (
                len(week_dates) == 7
                or (
                    idx == 0
                    and ctx is not None
                    and ctx.has_published_history
                    and ctx.boundary_week_prior_days + len(week_dates) == 7
                )
            )
            running_gross_7 += week_accrual_7
            cum_offs_at_week = max(0, running_gross_7 // 7)
            week_gross_delta = max(0, cum_offs_at_week - prev_cum_offs)
            prev_cum_offs = cum_offs_at_week

            week_fixed_non_auto = week_fixed_absorbed + week_pending_replacements + week_fixed_resolved_origin
            unpreempted_fixed = max(0, week_fixed_count - week_fixed_non_auto)
            if not has_flexible:
                week_required = unpreempted_fixed
            elif model_config.trailing_partial_week_policy == "UNCONSTRAINED" and not is_complete_week:
                week_required = unpreempted_fixed
                prev_cum_offs -= week_gross_delta
            else:
                max_achievable = unpreempted_fixed + week_non_absent_flexible
                week_after_preempted = max(0, week_gross_delta - week_fixed_non_auto)
                week_required = max(unpreempted_fixed, min(week_after_preempted, max_achievable))

            week_resolved_offs = sum(1 for d in week_dates if d in resolved_replacement_dates)
            week_target = week_required + week_resolved_offs

            actual_week_offs = sum(
                1
                for d in week_dates
                if schedule_map.get((emp_id, d)) is not None and schedule_map[(emp_id, d)].status == "WEEKLY_OFF"
            )
            if model_config.weekly_off_quota_mode == "EXACT":
                if actual_week_offs != week_target:
                    _add_issue(
                        issues,
                        code="WEEKLY_OFF_QUOTA_MISMATCH",
                        severity="ERROR",
                        category="WEEKLY_OFF_QUOTA",
                        message=(
                            f"Employee {emp_id} ISO week {iso_year}-W{iso_week:02d} has {actual_week_offs} "
                            f"WEEKLY_OFF day(s), expected exact quota {week_target}."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=week_dates[0],
                    )
            else:
                if actual_week_offs < week_target:
                    _add_issue(
                        issues,
                        code="WEEKLY_OFF_QUOTA_SHORTFALL",
                        severity="ERROR",
                        category="WEEKLY_OFF_QUOTA",
                        message=(
                            f"Employee {emp_id} ISO week {iso_year}-W{iso_week:02d} has {actual_week_offs} "
                            f"WEEKLY_OFF day(s), below required minimum {week_target}."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=week_dates[0],
                    )

            weekly_breakdowns.append(
                WeeklyOffWeekBreakdown(
                    iso_year=iso_year,
                    iso_week=iso_week,
                    dates_in_month=list(week_dates),
                    accrued_sevenths=week_accrual_7,
                    prior_boundary_offs_credited=prior_boundary_actual_offs if idx == 0 else 0,
                    required_offs_in_month=week_target,
                    available_non_absent_days=week_non_absent_flexible + unpreempted_fixed
                    if (model_config.trailing_partial_week_policy != "UNCONSTRAINED" or is_complete_week)
                    else len(week_dates),
                    fixed_off_days_count=week_fixed_count,
                    fixed_absorbed_count=week_fixed_absorbed,
                    pending_replacement_offs_count=week_pending_replacements,
                )
            )

        total_accrued_7 = prior_cf_7 + current_period_accrual_7
        gross_monthly_target = max(0, total_accrued_7 // 7)
        remaining_required = sum(wb.required_offs_in_month for wb in weekly_breakdowns)
        resolved_carried_here_count = sum(
            1
            for req in solve_result.replacement_off_requirements
            if req.employee_id == emp_id
            and req.status == "RESOLVED"
            and req.selected_replacement_date is not None
            and data.start_date <= req.selected_replacement_date <= data.end_date
            and req.holiday_date < data.start_date
        )
        resolved_origin_elsewhere_here_count = 0  # already excluded from week_required
        _ = resolved_origin_elsewhere_here_count
        actual_month_offs = sum(
            1
            for d in data.dates
            if schedule_map.get((emp_id, d)) is not None and schedule_map[(emp_id, d)].status == "WEEKLY_OFF"
        )
        if model_config.weekly_off_quota_mode == "EXACT":
            if actual_month_offs != remaining_required:
                _add_issue(
                    issues,
                    code="MONTHLY_WEEKLY_OFF_QUOTA_VIOLATION",
                    severity="ERROR",
                    category="WEEKLY_OFF_QUOTA",
                    message=(
                        f"Employee {emp_id} month total WEEKLY_OFF={actual_month_offs} != exact required {remaining_required}."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                )
        elif actual_month_offs < remaining_required:
            _add_issue(
                issues,
                code="MONTHLY_WEEKLY_OFF_QUOTA_VIOLATION",
                severity="ERROR",
                category="WEEKLY_OFF_QUOTA",
                message=(
                    f"Employee {emp_id} month total WEEKLY_OFF={actual_month_offs} < required minimum {remaining_required}."
                ),
                is_blocking=True,
                employee_id=emp_id,
            )

        total_pending = carried_pending_count + current_pending_replacements
        pending_7 = 7 * total_pending
        post_replacement_7 = (
            total_accrued_7
            - 7 * (remaining_required - resolved_carried_here_count + total_fixed_absorbed)
            - 7 * current_pending_replacements
        )
        ending_7 = post_replacement_7 + pending_7

        verified_ledger = EmployeeWeeklyOffLedger(
            employee_id=emp_id,
            prior_carry_forward_sevenths=prior_cf_7,
            boundary_week_prior_accrual_sevenths=prior_boundary_accrual_7,
            current_period_accrual_sevenths=current_period_accrual_7,
            total_accrued_sevenths=total_accrued_7,
            gross_monthly_target_offs=gross_monthly_target,
            actual_offs_already_taken=prior_boundary_actual_offs,
            fixed_absorbed_adjustment=total_fixed_absorbed,
            remaining_required_offs=remaining_required,
            ending_fractional_balance_sevenths=ending_7,
            pending_replacement_offs_count=total_pending,
            pending_replacement_sevenths=pending_7,
            post_replacement_fractional_balance_sevenths=post_replacement_7,
            carried_pending_replacement_offs_count=carried_pending_count,
            current_period_pending_replacement_offs_count=current_pending_replacements,
            weekly_breakdown=weekly_breakdowns,
        )
        verified_ledgers[emp_id] = verified_ledger

        solver_ledger = solve_result.weekly_off_ledgers.get(emp_id)
        if solver_ledger is not None:
            mismatches = []
            for attr in (
                "total_accrued_sevenths",
                "remaining_required_offs",
                "fixed_absorbed_adjustment",
                "pending_replacement_offs_count",
                "post_replacement_fractional_balance_sevenths",
                "ending_fractional_balance_sevenths",
            ):
                if getattr(solver_ledger, attr) != getattr(verified_ledger, attr):
                    mismatches.append(f"{attr}: solver={getattr(solver_ledger, attr)} vs actual={getattr(verified_ledger, attr)}")
            if mismatches:
                _add_issue(
                    issues,
                    code="LEDGER_ACCOUNTING_MISMATCH",
                    severity="ERROR",
                    category="WEEKLY_OFF_QUOTA",
                    message=(
                        f"Employee {emp_id} solver weekly-off ledger diverges from independent recalculation: "
                        + "; ".join(mismatches)
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                )

    return verified_ledgers, expected_rollovers


def _validate_capacity_packing_brands_and_rest(
    data: SchedulingInputData,
    model_config: ModelConfig,
    prior_context: Dict[str, PriorMonthEmployeeContext],
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_emp_date: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    weeks: List[Tuple[int, int, List[date]]],
    issues: List[ValidationIssue],
    verified_weekly_capacity_limits_minutes: Optional[Dict[Tuple[str, int, int], int]] = None,
) -> None:
    """Validate daily capacity (H5), weekly capacity (H6), workload packing (H3/H4), brand caps, and shift rest (H9)."""
    effective_brand_cap = (
        min(1, model_config.max_brands_per_employee_per_day)
        if (not model_config.allow_multi_brand_per_shift and model_config.max_brands_per_employee_per_day is not None)
        else (1 if not model_config.allow_multi_brand_per_shift else model_config.max_brands_per_employee_per_day)
    )
    ordered_dates = sorted(data.dates)

    for emp_id in sorted(data.employees.keys()):
        day_capacity_minutes_used: Dict[date, int] = {}

        # Per-day checks: H3/H4 packing, H5 daily capacity, multi-brand limit
        for d in ordered_dates:
            ds = schedule_map.get((emp_id, d))
            day_asgs = asg_by_emp_date.get((emp_id, d), [])
            if ds is None or ds.status != "WORK":
                day_capacity_minutes_used[d] = 0
                continue

            shift = data.shifts.get(ds.shift_id) if ds.shift_id else None
            shift_net_mins = shift.net_work_minutes if shift is not None else 0

            # Sum independently resolved required_minutes across assignments
            recomputed_workload_mins = 0
            distinct_brands: Set[str] = set()
            for asg in day_asgs:
                distinct_brands.add(asg.brand_id)
                cov_req = _resolve_coverage_on_date(data, asg.brand_id, asg.process_id, d)
                if cov_req is not None:
                    recomputed_workload_mins += cov_req.required_minutes_per_employee
                    if asg.assigned_minutes > 0 and asg.assigned_minutes != cov_req.required_minutes_per_employee:
                        _add_issue(
                            issues,
                            code="ASSIGNMENT_DURATION_MISMATCH",
                            severity="ERROR",
                            category="WORKLOAD",
                            message=(
                                f"Assignment ({asg.brand_id}, {asg.process_id}) for {emp_id} on {d} "
                                f"has {asg.assigned_minutes}m != required {cov_req.required_minutes_per_employee}m."
                            ),
                            is_blocking=True,
                            employee_id=emp_id,
                            conflict_date=d,
                            brand_id=asg.brand_id,
                            process_id=asg.process_id,
                        )
                else:
                    recomputed_workload_mins += asg.assigned_minutes

            if shift is not None and recomputed_workload_mins > shift_net_mins:
                _add_issue(
                    issues,
                    code="WORKLOAD_EXCEEDS_SHIFT_NET_MINUTES",
                    severity="ERROR",
                    category="WORKLOAD",
                    message=(
                        f"Employee {emp_id} on {d}: assigned process workload {recomputed_workload_mins}m "
                        f"exceeds shift '{shift.shift_id}' net duration {shift_net_mins}m."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                    shift_id=shift.shift_id,
                )

            if ds.assigned_minutes != recomputed_workload_mins or ds.buffer_minutes < 0:
                _add_issue(
                    issues,
                    code="DAY_SCHEDULE_HOURS_MISMATCH",
                    severity="ERROR",
                    category="WORKLOAD",
                    message=(
                        f"Employee {emp_id} on {d}: day schedule assigned_minutes={ds.assigned_minutes}m / "
                        f"buffer={ds.buffer_minutes}m inconsistent with workload={recomputed_workload_mins}m."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )

            if effective_brand_cap is not None and len(distinct_brands) > effective_brand_cap:
                _add_issue(
                    issues,
                    code="MULTI_BRAND_LIMIT_EXCEEDED",
                    severity="ERROR",
                    category="MULTI_BRAND",
                    message=(
                        f"Employee {emp_id} on {d} assigned to {len(distinct_brands)} brands "
                        f"({sorted(distinct_brands)}), exceeding configured limit {effective_brand_cap}."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )

            used_mins = shift_net_mins if model_config.capacity_counts_full_shift_hours else recomputed_workload_mins
            day_capacity_minutes_used[d] = used_mins

            cap_d = _resolve_capacity_on_date(data, emp_id, d)
            if cap_d is None:
                _add_issue(
                    issues,
                    code="MISSING_CAPACITY_FOR_DATE",
                    severity="ERROR",
                    category="CAPACITY",
                    message=f"No unambiguous capacity record effective for employee {emp_id} on {d}.",
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=d,
                )
            else:
                cap_daily_mins = int(round(cap_d.max_hours_per_day * 60))
                if used_mins > cap_daily_mins:
                    _add_issue(
                        issues,
                        code="DAILY_CAPACITY_EXCEEDED",
                        severity="ERROR",
                        category="CAPACITY",
                        message=(
                            f"Employee {emp_id} on {d} consumes {used_mins}m, exceeding daily capacity "
                            f"{cap_daily_mins}m ({cap_d.max_hours_per_day}h)."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d,
                    )

        # H6: Weekly capacity per ISO week (shared helper with model_builder & pre_solver_validator)
        ctx = prior_context.get(emp_id)

        def _resolve_weekly_cap_mins(d: date, _eid: str = emp_id) -> Optional[int]:
            cap_d = _resolve_capacity_on_date(data, _eid, d)
            if cap_d is None:
                return None
            return int(round(cap_d.max_hours_per_week * 60))

        for idx, (iso_year, iso_week, week_dates) in enumerate(weeks):
            has_history = ctx is not None and ctx.has_published_history
            prior_days = ctx.boundary_week_prior_days if ctx is not None else 0
            prior_cap_mins = ctx.boundary_week_prior_weekly_cap_minutes if ctx is not None else None
            month_used_mins = sum(day_capacity_minutes_used.get(d, 0) for d in week_dates)

            weekly_cap_mins, uses_verified_history = compute_weekly_capacity_limit_minutes(
                week_dates,
                is_first_week=(idx == 0),
                has_published_history=has_history,
                boundary_week_prior_days=prior_days,
                boundary_week_prior_weekly_cap_minutes=prior_cap_mins,
                resolve_daily_weekly_cap_minutes=_resolve_weekly_cap_mins,
            )
            if verified_weekly_capacity_limits_minutes is not None:
                verified_weekly_capacity_limits_minutes[(emp_id, iso_year, iso_week)] = weekly_cap_mins

            if uses_verified_history and ctx is not None:
                combined_used = ctx.boundary_week_actual_work_minutes + month_used_mins
                if combined_used > weekly_cap_mins:
                    _add_issue(
                        issues,
                        code="WEEKLY_CAPACITY_EXCEEDED",
                        severity="ERROR",
                        category="CAPACITY",
                        message=(
                            f"Employee {emp_id} boundary ISO week {iso_year}-W{iso_week:02d} consumes "
                            f"{combined_used}m (prior {ctx.boundary_week_actual_work_minutes}m + current "
                            f"{month_used_mins}m) > weekly limit {weekly_cap_mins}m."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=week_dates[0],
                    )
            else:
                if (
                    idx == 0
                    and ctx is not None
                    and ctx.has_published_history
                    and ctx.boundary_week_prior_days > 0
                    and ctx.boundary_week_prior_weekly_cap_minutes is None
                ):
                    _add_issue(
                        issues,
                        code="HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED",
                        severity="WARNING",
                        category="HISTORICAL",
                        message=(
                            f"Employee {emp_id} has published prior-month history covering "
                            f"{ctx.boundary_week_prior_days} boundary-week day(s) before {week_dates[0]}, "
                            "but prior weekly capacity was missing; full boundary-week capacity cannot be guaranteed."
                        ),
                        is_blocking=False,
                        employee_id=emp_id,
                        conflict_date=week_dates[0],
                    )
                if month_used_mins > weekly_cap_mins:
                    _add_issue(
                        issues,
                        code="WEEKLY_CAPACITY_EXCEEDED",
                        severity="ERROR",
                        category="CAPACITY",
                        message=(
                            f"Employee {emp_id} ISO week {iso_year}-W{iso_week:02d} consumes {month_used_mins}m, "
                            f"exceeding weekly limit {weekly_cap_mins}m."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=week_dates[0],
                    )

        # H9: Day 0 -> Day 1 and consecutive-day minimum rest threshold
        if ordered_dates and emp_id in data.day_0_shifts:
            d1 = ordered_dates[0]
            ds1 = schedule_map.get((emp_id, d1))
            hist_s0 = data.day_0_shifts[emp_id]
            cap_d1 = _resolve_capacity_on_date(data, emp_id, d1)
            if (
                ds1 is not None
                and ds1.status == "WORK"
                and ds1.shift_id in data.shifts
                and hist_s0.shift_id in data.shifts
                and cap_d1 is not None
            ):
                rest_h = calculate_rest_hours_between_shifts(
                    data.shifts[hist_s0.shift_id], data.shifts[ds1.shift_id]
                )
                rest_mins = int(round(rest_h * 60))
                min_rest_mins = int(round(cap_d1.min_rest_hours_between_shifts * 60))
                if rest_mins < min_rest_mins:
                    _add_issue(
                        issues,
                        code="BOUNDARY_SHIFT_REST_VIOLATION",
                        severity="ERROR",
                        category="SHIFT_REST",
                        message=(
                            f"Employee {emp_id} Day 0 ({hist_s0.shift_id}) -> {d1} ({ds1.shift_id}) "
                            f"gives {rest_h}h rest < minimum {cap_d1.min_rest_hours_between_shifts}h."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d1,
                        shift_id=ds1.shift_id,
                    )

        for i in range(1, len(ordered_dates)):
            d_prev = ordered_dates[i - 1]
            d_curr = ordered_dates[i]
            if (d_curr - d_prev).days != 1:
                continue
            ds_prev = schedule_map.get((emp_id, d_prev))
            ds_curr = schedule_map.get((emp_id, d_curr))
            cap_curr = _resolve_capacity_on_date(data, emp_id, d_curr)
            if (
                ds_prev is not None
                and ds_curr is not None
                and ds_prev.status == "WORK"
                and ds_curr.status == "WORK"
                and ds_prev.shift_id in data.shifts
                and ds_curr.shift_id in data.shifts
                and cap_curr is not None
            ):
                rest_h = calculate_rest_hours_between_shifts(
                    data.shifts[ds_prev.shift_id], data.shifts[ds_curr.shift_id]
                )
                rest_mins = int(round(rest_h * 60))
                min_rest_mins = int(round(cap_curr.min_rest_hours_between_shifts * 60))
                if rest_mins < min_rest_mins:
                    _add_issue(
                        issues,
                        code="INSUFFICIENT_SHIFT_REST",
                        severity="ERROR",
                        category="SHIFT_REST",
                        message=(
                            f"Employee {emp_id} shift transition {d_prev} ({ds_prev.shift_id}) -> "
                            f"{d_curr} ({ds_curr.shift_id}) gives {rest_h}h rest < required "
                            f"{cap_curr.min_rest_hours_between_shifts}h."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=d_curr,
                        shift_id=ds_curr.shift_id,
                    )


def _validate_replacement_off_obligations(
    data: SchedulingInputData,
    schedule_map: Dict[Tuple[str, date], ExtractedDaySchedule],
    asg_by_emp_date: Dict[Tuple[str, date], List[ExtractedProcessAssignment]],
    solve_result: RosterSolveResult,
    expected_rollovers: Dict[Tuple[str, date], str],
    issues: List[ValidationIssue],
) -> None:
    """Validate replacement-off obligations remain pending or validly manager-resolved without auto-approval."""
    reported_map: Dict[Tuple[str, date], List[ProposedReplacementOffRequirement]] = {}
    seen_selected_dates: Dict[Tuple[str, date], date] = {}

    for req in solve_result.replacement_off_requirements:
        reported_map.setdefault((req.employee_id, req.holiday_date), []).append(req)
        if req.auto_approved_comp_off or req.status not in {"PENDING_MANAGER_SELECTION", "RESOLVED"}:
            _add_issue(
                issues,
                code="AUTO_APPROVED_REPLACEMENT_OFF_PROHIBITED",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=(
                    f"Replacement-off obligation for employee {req.employee_id} (holiday {req.holiday_date}) "
                    f"must stay PENDING_MANAGER_SELECTION or manager-RESOLVED without auto-approval "
                    f"(got status='{req.status}', auto_approved={req.auto_approved_comp_off})."
                ),
                is_blocking=True,
                employee_id=req.employee_id,
                conflict_date=req.holiday_date,
            )
            continue

        if req.status == "RESOLVED":
            sel_date = req.selected_replacement_date
            if sel_date is None:
                _add_issue(
                    issues,
                    code="MISSING_REPLACEMENT_OFF_SELECTED_DATE",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=(
                        f"Resolved replacement-off obligation for employee {req.employee_id} "
                        f"(holiday {req.holiday_date}) is missing selected_replacement_date."
                    ),
                    is_blocking=True,
                    employee_id=req.employee_id,
                    conflict_date=req.holiday_date,
                )
                continue

            if sel_date < req.holiday_date:
                _add_issue(
                    issues,
                    code="INVALID_REPLACEMENT_OFF_DATE",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=(
                        f"Selected replacement date {sel_date} cannot precede holiday date {req.holiday_date} "
                        f"for employee {req.employee_id}."
                    ),
                    is_blocking=True,
                    employee_id=req.employee_id,
                    conflict_date=sel_date,
                )
                continue

            dup_key = (req.employee_id, sel_date)
            if dup_key in seen_selected_dates:
                _add_issue(
                    issues,
                    code="DUPLICATE_REPLACEMENT_OFF_DATE_SELECTION",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=(
                        f"Replacement date {sel_date} was selected multiple times for employee {req.employee_id}."
                    ),
                    is_blocking=True,
                    employee_id=req.employee_id,
                    conflict_date=sel_date,
                )
                continue
            seen_selected_dates[dup_key] = req.holiday_date

            # Validate schedule constraints when the selected replacement date falls within this roster month
            if data.start_date <= sel_date <= data.end_date:
                ds = schedule_map.get((req.employee_id, sel_date))
                if ds is None or ds.status != "WEEKLY_OFF":
                    _add_issue(
                        issues,
                        code="REPLACEMENT_OFF_SCHEDULE_MISMATCH",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Resolved replacement date {sel_date} for employee {req.employee_id} must have "
                            f"schedule status 'WEEKLY_OFF' (got '{ds.status if ds else None}')."
                        ),
                        is_blocking=True,
                        employee_id=req.employee_id,
                        conflict_date=sel_date,
                    )
                if data.get_absence(req.employee_id, sel_date) is not None:
                    _add_issue(
                        issues,
                        code="REPLACEMENT_OFF_ON_ABSENCE_DAY",
                        severity="ERROR",
                        category="AVAILABILITY",
                        message=(
                            f"Replacement date {sel_date} for employee {req.employee_id} conflicts with approved absence/comp-off."
                        ),
                        is_blocking=True,
                        employee_id=req.employee_id,
                        conflict_date=sel_date,
                    )
                if data.is_public_holiday(sel_date):
                    _add_issue(
                        issues,
                        code="REPLACEMENT_OFF_ON_PUBLIC_HOLIDAY",
                        severity="ERROR",
                        category="HOLIDAY",
                        message=(
                            f"Replacement date {sel_date} for employee {req.employee_id} cannot fall on a public holiday."
                        ),
                        is_blocking=True,
                        employee_id=req.employee_id,
                        conflict_date=sel_date,
                    )
                pol_sel = _resolve_policy_on_date(data, req.employee_id, sel_date)
                if (
                    pol_sel is not None
                    and pol_sel.policy_type == "FIXED"
                    and sel_date.weekday() in set(pol_sel.fixed_weekdays)
                ):
                    _add_issue(
                        issues,
                        code="REPLACEMENT_OFF_ON_FIXED_WEEKLY_OFF",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Replacement date {sel_date} for employee {req.employee_id} is already a fixed weekly-off day."
                        ),
                        is_blocking=True,
                        employee_id=req.employee_id,
                        conflict_date=sel_date,
                    )
                if asg_by_emp_date.get((req.employee_id, sel_date)):
                    _add_issue(
                        issues,
                        code="REPLACEMENT_OFF_HAS_ASSIGNMENTS",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Replacement date {sel_date} for employee {req.employee_id} still has process assignments."
                        ),
                        is_blocking=True,
                        employee_id=req.employee_id,
                        conflict_date=sel_date,
                    )

    for key in sorted(expected_rollovers.keys()):
        if key not in reported_map:
            _add_issue(
                issues,
                code="MISSING_REPLACEMENT_OFF_REQUIREMENT",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=(
                    f"Missing replacement-off requirement record for employee "
                    f"{key[0]} from holiday on {key[1]}."
                ),
                is_blocking=True,
                employee_id=key[0],
                conflict_date=key[1],
            )
        elif len(reported_map[key]) > 1:
            _add_issue(
                issues,
                code="DUPLICATE_REPLACEMENT_OFF_REQUIREMENT",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=(
                    f"Duplicate replacement-off requirement records ({len(reported_map[key])}) for "
                    f"employee {key[0]} on holiday {key[1]}."
                ),
                is_blocking=True,
                employee_id=key[0],
                conflict_date=key[1],
            )


def _validate_historical_and_mode_disclosures(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    issues: List[ValidationIssue],
) -> None:
    """Propagate non-blocking historical boundary warnings and diagnostic non-publishability warnings."""
    existing_keys = {(i.code, i.employee_id, i.conflict_date) for i in issues}

    for warn in data.warnings:
        if warn.code in {"HISTORICAL_REST_DATA_MISSING", "HISTORICAL_CAPACITY_DATA_MISSING"}:
            key = (warn.code, warn.employee_id, warn.conflict_date)
            if key not in existing_keys:
                existing_keys.add(key)
                _add_issue(
                    issues,
                    code=warn.code,
                    severity="WARNING",
                    category="HISTORICAL",
                    message=warn.message,
                    is_blocking=False,
                    employee_id=warn.employee_id,
                    conflict_date=warn.conflict_date,
                )

    for hist_warn in solve_result.historical_capacity_warnings:
        key = (hist_warn.code, hist_warn.employee_id, hist_warn.conflict_date)
        if key not in existing_keys:
            existing_keys.add(key)
            _add_issue(
                issues,
                code=hist_warn.code,
                severity="WARNING",
                category="HISTORICAL",
                message=hist_warn.message,
                is_blocking=False,
                employee_id=hist_warn.employee_id,
                conflict_date=hist_warn.conflict_date,
                details=hist_warn.details,
            )

    if solve_result.mode == "DIAGNOSTIC":
        _add_issue(
            issues,
            code="DIAGNOSTIC_MODE_NOT_PUBLISHABLE",
            severity="WARNING",
            category="PUBLISHABILITY",
            message="Roster was generated in DIAGNOSTIC mode and can never be published.",
            is_blocking=False,
        )


# =============================================================================
# PUBLIC INDEPENDENT VALIDATION ENTRY POINT
# =============================================================================

def validate_roster_solution(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    model_config: Optional[ModelConfig] = None,
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
    employee_qualifications: Optional[Dict[str, Set[str]]] = None,
) -> IndependentValidationResult:
    """Independently validate a solved roster against business rules and determine publishability.

    Performs zero database mutations and never trusts `solve_result.status` alone.
    """
    resolved_config = model_config or ModelConfig()
    resolved_config.validate()
    resolved_prior = prior_month_context or {}

    issues: List[ValidationIssue] = []
    weeks = _group_dates_by_iso_week(data.dates)
    verified_ledgers: Dict[str, EmployeeWeeklyOffLedger] = {}
    verified_weekly_caps: Dict[Tuple[str, int, int], int] = {}

    schedule_map, asg_by_emp_date, has_roster_to_check = _validate_structural_integrity(
        data, solve_result, issues
    )

    if has_roster_to_check:
        _validate_eligibility_and_qualifications(
            data, solve_result, employee_qualifications, issues
        )
        _validate_calendars_and_holidays(
            data, schedule_map, asg_by_emp_date, issues
        )
        _validate_staffing_coverage(
            data, solve_result, asg_by_emp_date, issues
        )
        _validate_absences(
            data, schedule_map, asg_by_emp_date, issues
        )
        verified_ledgers, expected_rollovers = _validate_weekly_offs_and_ledger(
            data, solve_result, resolved_config, resolved_prior, schedule_map, weeks, issues
        )
        _validate_capacity_packing_brands_and_rest(
            data,
            resolved_config,
            resolved_prior,
            schedule_map,
            asg_by_emp_date,
            weeks,
            issues,
            verified_weekly_capacity_limits_minutes=verified_weekly_caps,
        )
        _validate_replacement_off_obligations(
            data, schedule_map, asg_by_emp_date, solve_result, expected_rollovers, issues
        )

    _validate_historical_and_mode_disclosures(data, solve_result, issues)

    error_count = sum(1 for i in issues if i.is_blocking)
    warning_count = sum(1 for i in issues if not i.is_blocking and i.severity == "WARNING")
    info_count = sum(1 for i in issues if not i.is_blocking and i.severity == "INFO")

    is_valid = (error_count == 0)
    is_publishable = (
        is_valid
        and solve_result.mode == "STRICT"
        and solve_result.has_solution
        and solve_result.status in _SOLUTION_STATUSES
    )

    if not is_valid:
        validation_status = "FAILED"
        publishability_reason = (
            f"Validation failed with {error_count} hard-constraint violation(s); roster is not publishable."
        )
    elif solve_result.mode == "DIAGNOSTIC":
        validation_status = "PASSED_WITH_WARNINGS"
        publishability_reason = "Diagnostic rosters are never publishable, even when zero shortages occur."
    else:
        validation_status = "PASSED_WITH_WARNINGS" if warning_count > 0 else "PASSED"
        publishability_reason = "Independent validation passed for STRICT roster; eligible for publishing."

    return IndependentValidationResult(
        is_valid=is_valid,
        is_publishable=is_publishable,
        validation_status=validation_status,
        mode=solve_result.mode,
        error_count=error_count,
        warning_count=warning_count,
        info_count=info_count,
        publishability_reason=publishability_reason,
        issues=issues,
        verified_weekly_off_ledgers=verified_ledgers,
        verified_weekly_capacity_limits_minutes=verified_weekly_caps,
    )

