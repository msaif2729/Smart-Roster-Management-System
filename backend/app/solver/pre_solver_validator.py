"""Pre-Solver Configuration Validator for DataStraw Smart Roster Management System.

Validates loaded SchedulingInputData structures before CP-SAT model construction
according to Module 3 Final Technical Architecture (Revision v5).

Responsibilities:
- Reuses loaded SchedulingInputData structures with zero redundant DB queries.
- Never mutates or silently repairs invalid scheduling inputs.
- Distinguishes blocking errors (is_blocking=True, severity='ERROR') from
  non-blocking warnings/informational findings (is_blocking=False).
- Returns structured PreSolverValidationResult with stable error codes,
  affected employee/date/brand/process/shift identifiers, and clear messages.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.solver.capacity_utils import (
    compute_weekly_capacity_limit_minutes,
    group_dates_by_iso_week,
)
from app.solver.data_loader import SchedulingInputData


# =============================================================================
# VALIDATION RESULT DATA STRUCTURES
# =============================================================================

VALID_POLICY_TYPES = {"FIXED", "FLEXIBLE"}
VALID_ASSIGNMENT_TYPES = {"PRIMARY", "BACKUP", "TEMPORARY"}
VALID_HOLIDAY_POLICIES = {"WORK", "CLOSED"}
VALID_ABSENCE_TYPES = {"LEAVE", "COMP_OFF", "UNAVAILABLE"}


@dataclass
class ValidationIssue:
    """Represents a single pre-solver validation finding (blocking or non-blocking)."""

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
    """Structured container holding all pre-solver validation findings."""

    is_valid: bool
    can_solve: bool
    issues: List[ValidationIssue] = field(default_factory=list)

    @property
    def blocking_errors(self) -> List[ValidationIssue]:
        """Return all blocking validation errors that prevent CP-SAT solving."""
        return [issue for issue in self.issues if issue.is_blocking]

    @property
    def warnings(self) -> List[ValidationIssue]:
        """Return all non-blocking warnings and informational findings."""
        return [issue for issue in self.issues if not issue.is_blocking]

    @property
    def error_codes(self) -> Set[str]:
        """Return set of distinct blocking error codes."""
        return {issue.code for issue in self.issues if issue.is_blocking}

    @property
    def warning_codes(self) -> Set[str]:
        """Return set of distinct non-blocking warning/info codes."""
        return {issue.code for issue in self.issues if not issue.is_blocking}

    def get_issues_by_code(self, code: str) -> List[ValidationIssue]:
        """Return all validation issues matching a given stable code."""
        return [issue for issue in self.issues if issue.code == code]


# =============================================================================
# INTERNAL HELPERS
# =============================================================================

def _intervals_overlap_in_window(
    s1: date,
    e1: Optional[date],
    s2: date,
    e2: Optional[date],
    window_start: date,
    window_end: date,
) -> Optional[Tuple[date, date]]:
    """Return overlapping (start, end) within [window_start, window_end], or None."""
    eff_s1 = max(s1, window_start)
    eff_e1 = min(e1, window_end) if e1 is not None else window_end
    eff_s2 = max(s2, window_start)
    eff_e2 = min(e2, window_end) if e2 is not None else window_end

    if eff_s1 > eff_e1 or eff_s2 > eff_e2:
        return None

    overlap_start = max(eff_s1, eff_s2)
    overlap_end = min(eff_e1, eff_e2)
    if overlap_start <= overlap_end:
        return (overlap_start, overlap_end)
    return None


def _add_issue(
    issues: List[ValidationIssue],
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


# =============================================================================
# CATEGORY VALIDATORS
# =============================================================================

def _validate_required_master_config(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Validate planning period and presence of core active master collections."""
    if data.start_date > data.end_date or not data.dates:
        _add_issue(
            issues,
            code="INVALID_PLANNING_PERIOD",
            severity="ERROR",
            category="CONFIGURATION",
            message=(
                f"Invalid planning period for {data.year}-{data.month:02d}: "
                f"start_date={data.start_date}, end_date={data.end_date}, days={len(data.dates)}."
            ),
            is_blocking=True,
        )

    if not data.employees:
        _add_issue(
            issues,
            code="NO_ACTIVE_EMPLOYEES",
            severity="ERROR",
            category="CONFIGURATION",
            message="No active employees loaded for scheduling period.",
            is_blocking=True,
        )

    if not data.brands:
        _add_issue(
            issues,
            code="NO_ACTIVE_BRANDS",
            severity="ERROR",
            category="CONFIGURATION",
            message="No active brands loaded for scheduling period.",
            is_blocking=True,
        )

    if not data.processes:
        _add_issue(
            issues,
            code="NO_ACTIVE_PROCESSES",
            severity="ERROR",
            category="CONFIGURATION",
            message="No active processes loaded for scheduling period.",
            is_blocking=True,
        )

    if not data.shifts:
        _add_issue(
            issues,
            code="NO_ACTIVE_SHIFTS",
            severity="ERROR",
            category="SHIFT",
            message="No active shift templates loaded for scheduling period.",
            is_blocking=True,
        )


def _validate_references(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Validate referential integrity across all loaded scheduling structures."""
    for emp_id, emp in sorted(data.employees.items()):
        if emp.pod_id is not None and emp.pod_id not in data.pods:
            _add_issue(
                issues,
                code="INVALID_POD_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=f"Employee {emp_id} references unknown pod_id '{emp.pod_id}'.",
                is_blocking=True,
                employee_id=emp_id,
                details={"pod_id": emp.pod_id},
            )

    for pod_id, pod in sorted(data.pods.items()):
        if pod.lead_employee_id is not None and pod.lead_employee_id not in data.employees:
            _add_issue(
                issues,
                code="INVALID_POD_LEAD_REFERENCE",
                severity="WARNING",
                category="REFERENCE",
                message=(
                    f"Pod {pod_id} references lead_employee_id '{pod.lead_employee_id}', "
                    "which is not in active employees."
                ),
                is_blocking=False,
                employee_id=pod.lead_employee_id,
                details={"pod_id": pod_id, "lead_employee_id": pod.lead_employee_id},
            )

    for key_emp_id, cap in sorted(data.capacities.items()):
        if cap.employee_id not in data.employees or cap.employee_id != key_emp_id:
            _add_issue(
                issues,
                code="INVALID_CAPACITY_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Capacity record '{cap.capacity_id}' under key '{key_emp_id}' "
                    f"references invalid/unknown employee_id '{cap.employee_id}'."
                ),
                is_blocking=True,
                employee_id=cap.employee_id,
                details={"capacity_id": cap.capacity_id, "key_employee_id": key_emp_id},
            )

    for key_emp_id, cap_list in sorted(data.capacity_records.items()):
        for cap in cap_list:
            if cap.employee_id not in data.employees or cap.employee_id != key_emp_id:
                _add_issue(
                    issues,
                    code="INVALID_CAPACITY_REFERENCE",
                    severity="ERROR",
                    category="REFERENCE",
                    message=(
                        f"Capacity record '{cap.capacity_id}' under key '{key_emp_id}' "
                        f"references invalid/unknown employee_id '{cap.employee_id}'."
                    ),
                    is_blocking=True,
                    employee_id=cap.employee_id,
                    details={"capacity_id": cap.capacity_id, "key_employee_id": key_emp_id},
                )

    for key_emp_id, pol in sorted(data.weekly_off_policies.items()):
        if pol.employee_id not in data.employees or pol.employee_id != key_emp_id:
            _add_issue(
                issues,
                code="INVALID_POLICY_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Weekly-off policy '{pol.policy_id}' under key '{key_emp_id}' "
                    f"references invalid/unknown employee_id '{pol.employee_id}'."
                ),
                is_blocking=True,
                employee_id=pol.employee_id,
                details={"policy_id": pol.policy_id, "key_employee_id": key_emp_id},
            )

    for key_emp_id, pol_list in sorted(data.weekly_off_policy_records.items()):
        for pol in pol_list:
            if pol.employee_id not in data.employees or pol.employee_id != key_emp_id:
                _add_issue(
                    issues,
                    code="INVALID_POLICY_REFERENCE",
                    severity="ERROR",
                    category="REFERENCE",
                    message=(
                        f"Weekly-off policy '{pol.policy_id}' under key '{key_emp_id}' "
                        f"references invalid/unknown employee_id '{pol.employee_id}'."
                    ),
                    is_blocking=True,
                    employee_id=pol.employee_id,
                    details={"policy_id": pol.policy_id, "key_employee_id": key_emp_id},
                )

    for asgn in [*data.assignments, *data.invalid_assignments]:
        missing_targets = []
        if asgn.employee_id not in data.employees:
            missing_targets.append(f"employee_id={asgn.employee_id}")
        if asgn.brand_id not in data.brands:
            missing_targets.append(f"brand_id={asgn.brand_id}")
        if asgn.process_id not in data.processes:
            missing_targets.append(f"process_id={asgn.process_id}")

        if missing_targets:
            _add_issue(
                issues,
                code="INVALID_ASSIGNMENT_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Assignment '{asgn.assignment_id}' references unknown/inactive "
                    f"entities: {', '.join(missing_targets)}."
                ),
                is_blocking=True,
                employee_id=asgn.employee_id,
                brand_id=asgn.brand_id,
                process_id=asgn.process_id,
                details={"assignment_id": asgn.assignment_id},
            )

        if asgn.assignment_type not in VALID_ASSIGNMENT_TYPES:
            _add_issue(
                issues,
                code="INVALID_ASSIGNMENT_TYPE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Assignment '{asgn.assignment_id}' has unsupported assignment_type "
                    f"'{asgn.assignment_type}'. Expected one of {sorted(VALID_ASSIGNMENT_TYPES)}."
                ),
                is_blocking=True,
                employee_id=asgn.employee_id,
                brand_id=asgn.brand_id,
                process_id=asgn.process_id,
                details={"assignment_id": asgn.assignment_id, "assignment_type": asgn.assignment_type},
            )

    for (brand_id, process_id), rules in sorted(data.working_rules.items()):
        for rule in rules:
            invalid_parts = []
            if rule.brand_id not in data.brands or rule.brand_id != brand_id:
                invalid_parts.append(f"brand_id={rule.brand_id}")
            if rule.process_id not in data.processes or rule.process_id != process_id:
                invalid_parts.append(f"process_id={rule.process_id}")
            if invalid_parts:
                _add_issue(
                    issues,
                    code="INVALID_WORKING_RULE_REFERENCE",
                    severity="ERROR",
                    category="REFERENCE",
                    message=(
                        f"Working rule '{rule.working_rule_id}' references unknown/inactive "
                        f"entities: {', '.join(invalid_parts)}."
                    ),
                    is_blocking=True,
                    brand_id=rule.brand_id,
                    process_id=rule.process_id,
                    details={"working_rule_id": rule.working_rule_id},
                )

            if rule.public_holiday_policy not in VALID_HOLIDAY_POLICIES:
                _add_issue(
                    issues,
                    code="INVALID_HOLIDAY_POLICY",
                    severity="ERROR",
                    category="CONFIGURATION",
                    message=(
                        f"Working rule '{rule.working_rule_id}' has invalid "
                        f"public_holiday_policy '{rule.public_holiday_policy}'."
                    ),
                    is_blocking=True,
                    brand_id=rule.brand_id,
                    process_id=rule.process_id,
                    details={"working_rule_id": rule.working_rule_id},
                )

    for (brand_id, process_id), reqs in sorted(data.coverage_requirements.items()):
        for req in reqs:
            invalid_parts = []
            if req.brand_id not in data.brands or req.brand_id != brand_id:
                invalid_parts.append(f"brand_id={req.brand_id}")
            if req.process_id not in data.processes or req.process_id != process_id:
                invalid_parts.append(f"process_id={req.process_id}")
            if invalid_parts:
                _add_issue(
                    issues,
                    code="INVALID_COVERAGE_REFERENCE",
                    severity="ERROR",
                    category="REFERENCE",
                    message=(
                        f"Coverage requirement '{req.coverage_requirement_id}' references "
                        f"unknown/inactive entities: {', '.join(invalid_parts)}."
                    ),
                    is_blocking=True,
                    brand_id=req.brand_id,
                    process_id=req.process_id,
                    details={"coverage_requirement_id": req.coverage_requirement_id},
                )

    for (key_emp_id, key_date), abs_rec in sorted(data.absences.items()):
        if abs_rec.employee_id not in data.employees or abs_rec.employee_id != key_emp_id:
            _add_issue(
                issues,
                code="INVALID_ABSENCE_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Absence record '{abs_rec.source_id}' under key '{key_emp_id}' "
                    f"references unknown/inactive employee_id '{abs_rec.employee_id}'."
                ),
                is_blocking=True,
                employee_id=abs_rec.employee_id,
                conflict_date=abs_rec.work_date,
                details={"source_id": abs_rec.source_id, "source_table": abs_rec.source_table},
            )
        if abs_rec.absence_type not in VALID_ABSENCE_TYPES:
            _add_issue(
                issues,
                code="INVALID_ABSENCE_TYPE",
                severity="ERROR",
                category="ABSENCE",
                message=(
                    f"Absence record '{abs_rec.source_id}' has unsupported absence_type "
                    f"'{abs_rec.absence_type}'."
                ),
                is_blocking=True,
                employee_id=abs_rec.employee_id,
                conflict_date=abs_rec.work_date,
                details={"source_id": abs_rec.source_id},
            )
        if abs_rec.work_date < data.start_date or abs_rec.work_date > data.end_date or abs_rec.work_date != key_date:
            _add_issue(
                issues,
                code="OUT_OF_PERIOD_ABSENCE_DATE",
                severity="WARNING",
                category="ABSENCE",
                message=(
                    f"Absence record '{abs_rec.source_id}' for employee {abs_rec.employee_id} "
                    f"on {abs_rec.work_date} falls outside period {data.start_date}..{data.end_date} "
                    "or mismatches its lookup key."
                ),
                is_blocking=False,
                employee_id=abs_rec.employee_id,
                conflict_date=abs_rec.work_date,
            )

    for pref in data.preferences:
        if pref.employee_id not in data.employees:
            _add_issue(
                issues,
                code="INVALID_PREFERENCE_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Preference '{pref.preference_id}' references unknown/inactive "
                    f"employee_id '{pref.employee_id}'."
                ),
                is_blocking=True,
                employee_id=pref.employee_id,
                details={"preference_id": pref.preference_id},
            )
        if pref.preferred_shift_id is not None and pref.preferred_shift_id not in data.shifts:
            _add_issue(
                issues,
                code="INVALID_PREFERENCE_SHIFT_REFERENCE",
                severity="WARNING",
                category="REFERENCE",
                message=(
                    f"Preference '{pref.preference_id}' for employee {pref.employee_id} "
                    f"references unknown/inactive shift_id '{pref.preferred_shift_id}'. "
                    "Soft shift preference will have no matching shift."
                ),
                is_blocking=False,
                employee_id=pref.employee_id,
                shift_id=pref.preferred_shift_id,
                details={"preference_id": pref.preference_id},
            )

    for key_emp_id, hist in sorted(data.day_0_shifts.items()):
        if hist.employee_id not in data.employees or hist.employee_id != key_emp_id:
            _add_issue(
                issues,
                code="INVALID_HISTORICAL_SHIFT_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Historical Day 0 shift under key '{key_emp_id}' references "
                    f"unknown/inactive employee_id '{hist.employee_id}'."
                ),
                is_blocking=True,
                employee_id=hist.employee_id,
                conflict_date=hist.work_date,
                shift_id=hist.shift_id,
            )
        if hist.shift_id not in data.shifts:
            _add_issue(
                issues,
                code="INVALID_HISTORICAL_SHIFT_REFERENCE",
                severity="ERROR",
                category="REFERENCE",
                message=(
                    f"Historical Day 0 shift for employee {hist.employee_id} references "
                    f"unknown/inactive shift_id '{hist.shift_id}'."
                ),
                is_blocking=True,
                employee_id=hist.employee_id,
                conflict_date=hist.work_date,
                shift_id=hist.shift_id,
            )


def _validate_shifts_and_rest(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Validate shift durations, break durations, and rest-matrix consistency."""
    for shift_id, shift in sorted(data.shifts.items()):
        has_duration_issue = False
        if (
            shift.start_time == shift.end_time
            or shift.gross_duration_minutes <= 0
            or shift.gross_duration_minutes > 24 * 60
        ):
            _add_issue(
                issues,
                code="INVALID_SHIFT_DURATION",
                severity="ERROR",
                category="SHIFT",
                message=(
                    f"Shift '{shift_id}' ({shift.shift_name}) has invalid gross duration "
                    f"({shift.gross_duration_minutes} minutes, {shift.start_time}->{shift.end_time})."
                ),
                is_blocking=True,
                shift_id=shift_id,
            )
            has_duration_issue = True

        if shift.break_minutes < 0 or (
            shift.gross_duration_minutes > 0 and shift.break_minutes >= shift.gross_duration_minutes
        ):
            _add_issue(
                issues,
                code="INVALID_SHIFT_BREAK_DURATION",
                severity="ERROR",
                category="SHIFT",
                message=(
                    f"Shift '{shift_id}' ({shift.shift_name}) has invalid break_minutes={shift.break_minutes} "
                    f"for gross_duration_minutes={shift.gross_duration_minutes}."
                ),
                is_blocking=True,
                shift_id=shift_id,
            )
            has_duration_issue = True

        if not has_duration_issue and (shift.net_work_minutes <= 0 or shift.net_work_hours <= 0):
            _add_issue(
                issues,
                code="INVALID_SHIFT_DURATION",
                severity="ERROR",
                category="SHIFT",
                message=(
                    f"Shift '{shift_id}' ({shift.shift_name}) has non-positive net working duration "
                    f"({shift.net_work_minutes} minutes / {shift.net_work_hours}h)."
                ),
                is_blocking=True,
                shift_id=shift_id,
            )

    if data.shifts:
        shift_ids = sorted(data.shifts.keys())
        for s1_id in shift_ids:
            for s2_id in shift_ids:
                if (s1_id, s2_id) not in data.rest_matrix:
                    _add_issue(
                        issues,
                        code="MISSING_REST_MATRIX_ENTRY",
                        severity="ERROR",
                        category="SHIFT",
                        message=f"Rest matrix is missing transition entry for ({s1_id} -> {s2_id}).",
                        is_blocking=True,
                        shift_id=s1_id,
                        details={"from_shift_id": s1_id, "to_shift_id": s2_id},
                    )
                else:
                    rest_val = data.rest_matrix[(s1_id, s2_id)]
                    if rest_val < 0:
                        _add_issue(
                            issues,
                            code="INVALID_REST_CONFIGURATION",
                            severity="ERROR",
                            category="SHIFT",
                            message=(
                                f"Rest matrix transition ({s1_id} -> {s2_id}) has negative rest "
                                f"duration ({rest_val}h)."
                            ),
                            is_blocking=True,
                            shift_id=s1_id,
                            details={"from_shift_id": s1_id, "to_shift_id": s2_id, "rest_hours": rest_val},
                        )


def _get_employee_capacity_records(data: SchedulingInputData, emp_id: str) -> List[Any]:
    """Return preserved list of capacity records, falling back to single-entry dict for synthetic fixtures."""
    recs = data.capacity_records.get(emp_id)
    if recs:
        return list(recs)
    cap = data.capacities.get(emp_id)
    return [cap] if cap is not None else []


def _get_employee_policy_records(data: SchedulingInputData, emp_id: str) -> List[Any]:
    """Return preserved list of weekly-off policy records, falling back to single-entry dict."""
    recs = data.weekly_off_policy_records.get(emp_id)
    if recs:
        return list(recs)
    pol = data.weekly_off_policies.get(emp_id)
    return [pol] if pol is not None else []


def _validate_capacities(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Validate employee daily/weekly hour limits, contractual rest thresholds, and date coverage."""
    shift_net_hours = [s.net_work_hours for s in data.shifts.values() if s.net_work_hours > 0]
    min_shift_hours = min(shift_net_hours) if shift_net_hours else None
    shift_net_mins = [s.net_work_minutes for s in data.shifts.values() if s.net_work_minutes > 0]
    min_shift_net_mins = min(shift_net_mins) if shift_net_mins else None
    iso_weeks = group_dates_by_iso_week(data.dates) if data.dates else []

    valid_rest_values = [
        data.rest_matrix[(s1, s2)]
        for s1 in data.shifts
        for s2 in data.shifts
        if (s1, s2) in data.rest_matrix and data.rest_matrix[(s1, s2)] >= 0
    ]
    max_possible_rest = max(valid_rest_values) if valid_rest_values else None

    for emp_id in sorted(data.employees.keys()):
        recs = _get_employee_capacity_records(data, emp_id)
        if not recs:
            _add_issue(
                issues,
                code="MISSING_EMPLOYEE_CAPACITY",
                severity="ERROR",
                category="CAPACITY",
                message=(
                    f"Employee {emp_id} has no explicit employee_capacity record configured "
                    f"for {data.year}-{data.month:02d}."
                ),
                is_blocking=True,
                employee_id=emp_id,
            )
            continue

        valid_date_recs = []
        for cap in recs:
            if cap.is_fallback:
                _add_issue(
                    issues,
                    code="UNRESOLVED_FALLBACK_CAPACITY",
                    severity="ERROR",
                    category="CAPACITY",
                    message=f"Employee {emp_id} is using an unverified fallback capacity record.",
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )

            if cap.effective_from is not None and cap.effective_to is not None and cap.effective_from > cap.effective_to:
                _add_issue(
                    issues,
                    code="INVALID_EFFECTIVE_DATE_RANGE",
                    severity="ERROR",
                    category="EFFECTIVE_DATE",
                    message=(
                        f"Employee {emp_id} capacity '{cap.capacity_id}' has invalid effective range "
                        f"({cap.effective_from} > {cap.effective_to})."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )
            else:
                valid_date_recs.append(cap)

            if cap.max_hours_per_day <= 0 or cap.max_hours_per_day > 24.0:
                _add_issue(
                    issues,
                    code="INVALID_EMPLOYEE_CAPACITY",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} capacity '{cap.capacity_id}' has invalid "
                        f"max_hours_per_day={cap.max_hours_per_day}. Must be in (0, 24]."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )

            if cap.max_hours_per_week <= 0 or cap.max_hours_per_week > 168.0:
                _add_issue(
                    issues,
                    code="INVALID_EMPLOYEE_CAPACITY",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} capacity '{cap.capacity_id}' has invalid "
                        f"max_hours_per_week={cap.max_hours_per_week}. Must be in (0, 168]."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )

            if (
                cap.max_hours_per_day > 0
                and cap.max_hours_per_week > 0
                and cap.max_hours_per_week < cap.max_hours_per_day
            ):
                _add_issue(
                    issues,
                    code="INVALID_EMPLOYEE_CAPACITY",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} capacity '{cap.capacity_id}' has "
                        f"max_hours_per_week={cap.max_hours_per_week} less than "
                        f"max_hours_per_day={cap.max_hours_per_day}."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )

            if cap.min_rest_hours_between_shifts < 0 or cap.min_rest_hours_between_shifts > 24.0:
                _add_issue(
                    issues,
                    code="INVALID_REST_CONFIGURATION",
                    severity="ERROR",
                    category="SHIFT",
                    message=(
                        f"Employee {emp_id} capacity '{cap.capacity_id}' has invalid "
                        f"min_rest_hours_between_shifts={cap.min_rest_hours_between_shifts}. Must be in [0, 24]."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )
            elif max_possible_rest is not None and cap.min_rest_hours_between_shifts > max_possible_rest:
                _add_issue(
                    issues,
                    code="RESTRICTIVE_REST_CONFIGURATION",
                    severity="WARNING",
                    category="SHIFT",
                    message=(
                        f"Employee {emp_id} requires {cap.min_rest_hours_between_shifts}h rest between shifts, "
                        f"exceeding the maximum achievable transition rest ({max_possible_rest}h). "
                        "Employee cannot be scheduled on consecutive days."
                    ),
                    is_blocking=False,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )

            if min_shift_hours is not None and 0 < cap.max_hours_per_day < min_shift_hours:
                _add_issue(
                    issues,
                    code="CAPACITY_BELOW_MIN_SHIFT_HOURS",
                    severity="WARNING",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} capacity '{cap.capacity_id}' max_hours_per_day={cap.max_hours_per_day}h "
                        f"is below shortest active shift net duration ({min_shift_hours}h). Under full-shift "
                        "capacity accounting (Option A), no shift can be assigned."
                    ),
                    is_blocking=False,
                    employee_id=emp_id,
                    details={"capacity_id": cap.capacity_id},
                )

        # Ensure every scheduling date is covered by a capacity record when dates are specified
        if valid_date_recs and data.dates and any(
            r.effective_from is not None or r.effective_to is not None for r in valid_date_recs
        ):
            uncovered = [
                d for d in data.dates
                if not any(
                    (r.effective_from is None or r.effective_from <= d)
                    and (r.effective_to is None or r.effective_to >= d)
                    for r in valid_date_recs
                )
            ]
            if uncovered:
                _add_issue(
                    issues,
                    code="INCOMPLETE_CAPACITY_DATE_COVERAGE",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} capacity records leave {len(uncovered)} scheduling date(s) "
                        f"uncovered (first gap: {uncovered[0]})."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    conflict_date=uncovered[0],
                    details={"uncovered_count": len(uncovered)},
                )

        # Evaluate ISO-week / partial-week capacity using the shared H6 calculator
        if valid_date_recs and min_shift_net_mins is not None and iso_weeks:
            def _resolve_weekly_cap_mins_for_emp(d: date, _recs=valid_date_recs) -> Optional[int]:
                matches = [
                    r for r in _recs
                    if (r.effective_from is None or r.effective_from <= d)
                    and (r.effective_to is None or r.effective_to >= d)
                ]
                if len(matches) == 1 and matches[0].max_hours_per_week > 0:
                    return int(round(matches[0].max_hours_per_week * 60))
                if not matches:
                    cap_fallback = data.get_capacity(emp_id, d)
                    if cap_fallback is not None and cap_fallback.max_hours_per_week > 0:
                        return int(round(cap_fallback.max_hours_per_week * 60))
                return None

            for idx, (iso_year, iso_week, week_dates) in enumerate(iso_weeks):
                weekly_cap_mins, _ = compute_weekly_capacity_limit_minutes(
                    week_dates,
                    is_first_week=(idx == 0),
                    has_published_history=False,
                    boundary_week_prior_days=0,
                    boundary_week_prior_weekly_cap_minutes=None,
                    resolve_daily_weekly_cap_minutes=_resolve_weekly_cap_mins_for_emp,
                )
                if 0 < weekly_cap_mins < min_shift_net_mins:
                    _add_issue(
                        issues,
                        code="WEEKLY_CAPACITY_BELOW_MIN_SHIFT_HOURS",
                        severity="WARNING",
                        category="CAPACITY",
                        message=(
                            f"Employee {emp_id} ISO week {iso_year}-W{iso_week:02d} effective weekly capacity "
                            f"({weekly_cap_mins}m) is below shortest active shift net duration ({min_shift_net_mins}m). "
                            "No shift can be assigned in this week under full-shift capacity accounting."
                        ),
                        is_blocking=False,
                        employee_id=emp_id,
                        conflict_date=week_dates[0],
                        details={
                            "iso_year": iso_year,
                            "iso_week": iso_week,
                            "weekly_cap_minutes": weekly_cap_mins,
                            "min_shift_net_minutes": min_shift_net_mins,
                        },
                    )


def _validate_weekly_off_policies(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Validate weekly-off policies across single and multi-record effective periods."""
    all_emp_ids = sorted(set(data.employees.keys()) | set(data.unresolved_policy_employees))
    for emp_id in all_emp_ids:
        recs = _get_employee_policy_records(data, emp_id)
        if not recs:
            _add_issue(
                issues,
                code="MISSING_WEEKLY_OFF_POLICY",
                severity="ERROR",
                category="WEEKLY_OFF_POLICY",
                message=(
                    f"Employee {emp_id} has no active weekly-off policy configured "
                    f"for {data.year}-{data.month:02d}. Policy is unresolved."
                ),
                is_blocking=True,
                employee_id=emp_id,
            )
            continue

        valid_date_policies: List[Any] = []
        valid_fixed_policies: Set[Optional[str]] = set()

        for pol in recs:
            if not pol.is_configured:
                _add_issue(
                    issues,
                    code="MISSING_WEEKLY_OFF_POLICY",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=(
                        f"Employee {emp_id} weekly-off policy '{pol.policy_id}' is marked unconfigured "
                        f"for {data.year}-{data.month:02d}."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"policy_id": pol.policy_id},
                )
                continue

            if pol.effective_from is not None and pol.effective_to is not None and pol.effective_from > pol.effective_to:
                _add_issue(
                    issues,
                    code="INVALID_EFFECTIVE_DATE_RANGE",
                    severity="ERROR",
                    category="EFFECTIVE_DATE",
                    message=(
                        f"Employee {emp_id} weekly-off policy '{pol.policy_id}' has invalid effective range "
                        f"({pol.effective_from} > {pol.effective_to})."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"policy_id": pol.policy_id},
                )
            else:
                valid_date_policies.append(pol)

            if pol.policy_type not in VALID_POLICY_TYPES:
                _add_issue(
                    issues,
                    code="INVALID_WEEKLY_OFF_POLICY_TYPE",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=(
                        f"Employee {emp_id} has unsupported policy_type '{pol.policy_type}'. "
                        f"Expected one of {sorted(VALID_POLICY_TYPES)}."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"policy_id": pol.policy_id, "policy_type": pol.policy_type},
                )
                continue

            quota_valid = (0 <= pol.offs_per_week <= 7)
            if not quota_valid:
                _add_issue(
                    issues,
                    code="INVALID_WEEKLY_OFF_QUOTA",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=(
                        f"Employee {emp_id} has invalid offs_per_week={pol.offs_per_week}. "
                        "Must be between 0 and 7."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                    details={"policy_id": pol.policy_id, "offs_per_week": pol.offs_per_week},
                )

            if pol.policy_type == "FIXED":
                invalid_days = [wd for wd in pol.fixed_weekdays if wd < 0 or wd > 6]
                if invalid_days:
                    _add_issue(
                        issues,
                        code="INVALID_FIXED_WEEKLY_OFF_WEEKDAY",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} fixed weekly-off policy contains out-of-range weekday(s) "
                            f"{invalid_days}. Valid weekdays are 0 (Mon) through 6 (Sun)."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        details={"policy_id": pol.policy_id, "invalid_weekdays": invalid_days},
                    )

                has_duplicates = len(pol.fixed_weekdays) != len(set(pol.fixed_weekdays))
                if has_duplicates:
                    _add_issue(
                        issues,
                        code="DUPLICATE_FIXED_WEEKLY_OFF_DAYS",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} fixed weekly-off policy contains duplicate weekdays: "
                            f"{pol.fixed_weekdays}."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        details={"policy_id": pol.policy_id, "fixed_weekdays": list(pol.fixed_weekdays)},
                    )

                if quota_valid and len(pol.fixed_weekdays) != pol.offs_per_week:
                    _add_issue(
                        issues,
                        code="POLICY_MISMATCH_FIXED_DAYS_COUNT",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} has configured quota offs_per_week = {pol.offs_per_week}, "
                            f"but {len(pol.fixed_weekdays)} fixed days are configured in weekly_off_policy_days "
                            f"({pol.fixed_weekdays}). Reconcile policy before solving."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        details={
                            "policy_id": pol.policy_id,
                            "offs_per_week": pol.offs_per_week,
                            "fixed_weekdays": list(pol.fixed_weekdays),
                        },
                    )
                elif quota_valid and not invalid_days and not has_duplicates:
                    valid_fixed_policies.add(pol.policy_id)
            else:
                if pol.fixed_weekdays:
                    _add_issue(
                        issues,
                        code="UNEXPECTED_FIXED_DAYS_ON_FLEXIBLE_POLICY",
                        severity="WARNING",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} has policy_type='FLEXIBLE' but also has fixed_weekdays="
                            f"{pol.fixed_weekdays}. Fixed days are not applied under FLEXIBLE policies."
                        ),
                        is_blocking=False,
                        employee_id=emp_id,
                        details={"policy_id": pol.policy_id, "fixed_weekdays": list(pol.fixed_weekdays)},
                    )

        # Evaluate date-level FIXED off collisions using the policy effective on each date d
        for d in data.dates:
            matching_on_d = [
                p for p in valid_date_policies
                if (p.effective_from is None or p.effective_from <= d)
                and (p.effective_to is None or p.effective_to >= d)
            ]
            if len(matching_on_d) != 1:
                continue
            pol_d = matching_on_d[0]
            if pol_d.policy_type == "FIXED" and pol_d.policy_id in valid_fixed_policies:
                if d.weekday() in set(pol_d.fixed_weekdays):
                    abs_rec = data.absences.get((emp_id, d))
                    if abs_rec is not None:
                        _add_issue(
                            issues,
                            code="FIXED_OFF_CONCURRENT_WITH_LEAVE",
                            severity="INFO",
                            category="WEEKLY_OFF_POLICY",
                            message=(
                                f"Employee {emp_id} has {abs_rec.absence_type} ({abs_rec.source_id}) "
                                f"on fixed weekly-off date {d}. Status records {abs_rec.absence_type} "
                                "and the fixed rest day is absorbed."
                            ),
                            is_blocking=False,
                            employee_id=emp_id,
                            conflict_date=d,
                            details={"absence_type": abs_rec.absence_type, "source_id": abs_rec.source_id},
                        )
                    elif d in data.public_holidays:
                        hol = data.public_holidays[d]
                        _add_issue(
                            issues,
                            code="UNRESOLVED_HOLIDAY_ON_FIXED_OFF",
                            severity="WARNING",
                            category="WEEKLY_OFF_POLICY",
                            message=(
                                f"Public holiday '{hol.holiday_name}' on {d} coincides with employee "
                                f"{emp_id}'s fixed weekly off. Provisional baseline records HOLIDAY "
                                "without compensatory rollover."
                            ),
                            is_blocking=False,
                            employee_id=emp_id,
                            conflict_date=d,
                            details={"holiday_id": hol.holiday_id, "holiday_name": hol.holiday_name},
                        )

        # Check coverage gaps across data.dates
        if valid_date_policies and data.dates and any(
            p.effective_from is not None or p.effective_to is not None for p in valid_date_policies
        ):
            uncovered = [
                d for d in data.dates
                if not any(
                    (p.effective_from is None or p.effective_from <= d)
                    and (p.effective_to is None or p.effective_to >= d)
                    for p in valid_date_policies
                )
            ]
            if uncovered:
                if len(recs) == 1:
                    pol = recs[0]
                    _add_issue(
                        issues,
                        code="PARTIAL_WEEKLY_OFF_POLICY_COVERAGE",
                        severity="WARNING",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} weekly-off policy '{pol.policy_id}' covers only "
                            f"({pol.effective_from}..{pol.effective_to}), not the full month "
                            f"({data.start_date}..{data.end_date})."
                        ),
                        is_blocking=False,
                        employee_id=emp_id,
                        details={"policy_id": pol.policy_id},
                    )
                else:
                    _add_issue(
                        issues,
                        code="INCOMPLETE_WEEKLY_OFF_POLICY_COVERAGE",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"Employee {emp_id} weekly-off policy records leave {len(uncovered)} scheduling "
                            f"date(s) uncovered (first gap: {uncovered[0]})."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        conflict_date=uncovered[0],
                        details={"uncovered_count": len(uncovered)},
                    )


def _validate_effective_date_overlaps(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Detect invalid date ranges and overlapping effective-date records within the month."""
    # 1. Employee assignments grouped by (employee_id, brand_id, process_id)
    grouped_assignments: Dict[Tuple[str, str, str], List[Any]] = {}
    for asgn in data.assignments:
        if asgn.valid_to is not None and asgn.valid_from > asgn.valid_to:
            _add_issue(
                issues,
                code="INVALID_EFFECTIVE_DATE_RANGE",
                severity="ERROR",
                category="EFFECTIVE_DATE",
                message=(
                    f"Assignment '{asgn.assignment_id}' has invalid date range "
                    f"({asgn.valid_from} > {asgn.valid_to})."
                ),
                is_blocking=True,
                employee_id=asgn.employee_id,
                brand_id=asgn.brand_id,
                process_id=asgn.process_id,
                details={"assignment_id": asgn.assignment_id},
            )
            continue

        key = (asgn.employee_id, asgn.brand_id, asgn.process_id)
        grouped_assignments.setdefault(key, []).append(asgn)

    for (emp_id, brand_id, process_id), asgns in sorted(grouped_assignments.items()):
        if len(asgns) < 2:
            continue
        for i in range(len(asgns)):
            for j in range(i + 1, len(asgns)):
                a1, a2 = asgns[i], asgns[j]
                overlap = _intervals_overlap_in_window(
                    a1.valid_from, a1.valid_to, a2.valid_from, a2.valid_to,
                    data.start_date, data.end_date,
                )
                if overlap is not None:
                    _add_issue(
                        issues,
                        code="OVERLAPPING_EMPLOYEE_ASSIGNMENT",
                        severity="ERROR",
                        category="EFFECTIVE_DATE",
                        message=(
                            f"Employee {emp_id} has overlapping active assignments for ({brand_id}, {process_id}): "
                            f"'{a1.assignment_id}' ({a1.assignment_type}) and '{a2.assignment_id}' ({a2.assignment_type}) "
                            f"overlap on {overlap[0]}..{overlap[1]}."
                        ),
                        is_blocking=True,
                        employee_id=emp_id,
                        brand_id=brand_id,
                        process_id=process_id,
                        conflict_date=overlap[0],
                        details={
                            "assignment_ids": [a1.assignment_id, a2.assignment_id],
                            "overlap_start": overlap[0].isoformat(),
                            "overlap_end": overlap[1].isoformat(),
                        },
                    )

    # 2. Process working rules grouped by (brand_id, process_id)
    for (brand_id, process_id), rules in sorted(data.working_rules.items()):
        valid_rules = []
        for r in rules:
            if r.effective_to is not None and r.effective_from > r.effective_to:
                _add_issue(
                    issues,
                    code="INVALID_EFFECTIVE_DATE_RANGE",
                    severity="ERROR",
                    category="EFFECTIVE_DATE",
                    message=(
                        f"Working rule '{r.working_rule_id}' for ({brand_id}, {process_id}) has invalid "
                        f"date range ({r.effective_from} > {r.effective_to})."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    details={"working_rule_id": r.working_rule_id},
                )
            else:
                valid_rules.append(r)

        if len(valid_rules) >= 2:
            for i in range(len(valid_rules)):
                for j in range(i + 1, len(valid_rules)):
                    r1, r2 = valid_rules[i], valid_rules[j]
                    overlap = _intervals_overlap_in_window(
                        r1.effective_from, r1.effective_to, r2.effective_from, r2.effective_to,
                        data.start_date, data.end_date,
                    )
                    if overlap is not None:
                        _add_issue(
                            issues,
                            code="OVERLAPPING_WORKING_RULES",
                            severity="ERROR",
                            category="EFFECTIVE_DATE",
                            message=(
                                f"Overlapping active process working rules for ({brand_id}, {process_id}): "
                                f"'{r1.working_rule_id}' and '{r2.working_rule_id}' overlap on "
                                f"{overlap[0]}..{overlap[1]}."
                            ),
                            is_blocking=True,
                            brand_id=brand_id,
                            process_id=process_id,
                            conflict_date=overlap[0],
                            details={
                                "working_rule_ids": [r1.working_rule_id, r2.working_rule_id],
                                "overlap_start": overlap[0].isoformat(),
                                "overlap_end": overlap[1].isoformat(),
                            },
                        )

    # 3. Coverage requirements grouped by (brand_id, process_id)
    for (brand_id, process_id), reqs in sorted(data.coverage_requirements.items()):
        valid_reqs = []
        for req in reqs:
            if req.effective_to is not None and req.effective_from > req.effective_to:
                _add_issue(
                    issues,
                    code="INVALID_EFFECTIVE_DATE_RANGE",
                    severity="ERROR",
                    category="EFFECTIVE_DATE",
                    message=(
                        f"Coverage requirement '{req.coverage_requirement_id}' for ({brand_id}, {process_id}) "
                        f"has invalid date range ({req.effective_from} > {req.effective_to})."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    details={"coverage_requirement_id": req.coverage_requirement_id},
                )
            else:
                valid_reqs.append(req)

        if len(valid_reqs) >= 2:
            for i in range(len(valid_reqs)):
                for j in range(i + 1, len(valid_reqs)):
                    c1, c2 = valid_reqs[i], valid_reqs[j]
                    overlap = _intervals_overlap_in_window(
                        c1.effective_from, c1.effective_to, c2.effective_from, c2.effective_to,
                        data.start_date, data.end_date,
                    )
                    if overlap is not None:
                        _add_issue(
                            issues,
                            code="OVERLAPPING_COVERAGE_REQUIREMENTS",
                            severity="ERROR",
                            category="EFFECTIVE_DATE",
                            message=(
                                f"Overlapping active coverage requirements for ({brand_id}, {process_id}): "
                                f"'{c1.coverage_requirement_id}' and '{c2.coverage_requirement_id}' overlap "
                                f"on {overlap[0]}..{overlap[1]}."
                            ),
                            is_blocking=True,
                            brand_id=brand_id,
                            process_id=process_id,
                            conflict_date=overlap[0],
                            details={
                                "coverage_requirement_ids": [
                                    c1.coverage_requirement_id,
                                    c2.coverage_requirement_id,
                                ],
                                "overlap_start": overlap[0].isoformat(),
                                "overlap_end": overlap[1].isoformat(),
                            },
                        )


    # 4. Employee capacities grouped by employee_id
    for emp_id, caps in sorted(data.capacity_records.items()):
        valid_caps = [
            c for c in caps
            if not (c.effective_from is not None and c.effective_to is not None and c.effective_from > c.effective_to)
        ]
        if len(valid_caps) >= 2:
            if emp_id in data.capacities:
                _add_issue(
                    issues,
                    code="AMBIGUOUS_SINGLE_CAPACITY_MAPPING",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} has {len(valid_caps)} capacity records, so single-entry "
                        "capacities lookup must not be populated."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                )
            for i in range(len(valid_caps)):
                for j in range(i + 1, len(valid_caps)):
                    c1, c2 = valid_caps[i], valid_caps[j]
                    s1 = c1.effective_from or data.start_date
                    s2 = c2.effective_from or data.start_date
                    overlap = _intervals_overlap_in_window(
                        s1, c1.effective_to, s2, c2.effective_to,
                        data.start_date, data.end_date,
                    )
                    if overlap is not None:
                        _add_issue(
                            issues,
                            code="OVERLAPPING_EMPLOYEE_CAPACITY",
                            severity="ERROR",
                            category="EFFECTIVE_DATE",
                            message=(
                                f"Employee {emp_id} has overlapping employee_capacity records: "
                                f"'{c1.capacity_id}' and '{c2.capacity_id}' overlap on "
                                f"{overlap[0]}..{overlap[1]}."
                            ),
                            is_blocking=True,
                            employee_id=emp_id,
                            conflict_date=overlap[0],
                            details={
                                "capacity_ids": [c1.capacity_id, c2.capacity_id],
                                "overlap_start": overlap[0].isoformat(),
                                "overlap_end": overlap[1].isoformat(),
                            },
                        )

    # 5. Weekly-off policies grouped by employee_id
    for emp_id, pols in sorted(data.weekly_off_policy_records.items()):
        valid_pols = [
            p for p in pols
            if not (p.effective_from is not None and p.effective_to is not None and p.effective_from > p.effective_to)
        ]
        if len(valid_pols) >= 2:
            if emp_id in data.weekly_off_policies:
                _add_issue(
                    issues,
                    code="AMBIGUOUS_SINGLE_POLICY_MAPPING",
                    severity="ERROR",
                    category="WEEKLY_OFF_POLICY",
                    message=(
                        f"Employee {emp_id} has {len(valid_pols)} weekly-off policy records, so single-entry "
                        "weekly_off_policies lookup must not be populated."
                    ),
                    is_blocking=True,
                    employee_id=emp_id,
                )
            for i in range(len(valid_pols)):
                for j in range(i + 1, len(valid_pols)):
                    p1, p2 = valid_pols[i], valid_pols[j]
                    s1 = p1.effective_from or data.start_date
                    s2 = p2.effective_from or data.start_date
                    overlap = _intervals_overlap_in_window(
                        s1, p1.effective_to, s2, p2.effective_to,
                        data.start_date, data.end_date,
                    )
                    if overlap is not None:
                        _add_issue(
                            issues,
                            code="OVERLAPPING_WEEKLY_OFF_POLICIES",
                            severity="ERROR",
                            category="EFFECTIVE_DATE",
                            message=(
                                f"Employee {emp_id} has overlapping active weekly_off_policies: "
                                f"'{p1.policy_id}' and '{p2.policy_id}' overlap on "
                                f"{overlap[0]}..{overlap[1]}."
                            ),
                            is_blocking=True,
                            employee_id=emp_id,
                            conflict_date=overlap[0],
                            details={
                                "policy_ids": [p1.policy_id, p2.policy_id],
                                "overlap_start": overlap[0].isoformat(),
                                "overlap_end": overlap[1].isoformat(),
                            },
                        )


def _validate_coverage_values(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Validate minimum/maximum staffing bounds and required workload hours."""
    valid_shift_net_mins = [s.net_work_minutes for s in data.shifts.values() if s.net_work_minutes > 0]
    max_shift_net_mins = max(valid_shift_net_mins) if valid_shift_net_mins else None

    for (brand_id, process_id), reqs in sorted(data.coverage_requirements.items()):
        for req in reqs:
            if req.minimum_staff < 0:
                _add_issue(
                    issues,
                    code="INVALID_COVERAGE_MINIMUM",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Coverage requirement '{req.coverage_requirement_id}' for ({brand_id}, {process_id}) "
                        f"has negative minimum_staff={req.minimum_staff}."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    details={"coverage_requirement_id": req.coverage_requirement_id},
                )

            if req.maximum_staff is not None:
                if req.maximum_staff < 0:
                    _add_issue(
                        issues,
                        code="INVALID_COVERAGE_MAXIMUM",
                        severity="ERROR",
                        category="COVERAGE",
                        message=(
                            f"Coverage requirement '{req.coverage_requirement_id}' for ({brand_id}, {process_id}) "
                            f"has negative maximum_staff={req.maximum_staff}."
                        ),
                        is_blocking=True,
                        brand_id=brand_id,
                        process_id=process_id,
                        details={"coverage_requirement_id": req.coverage_requirement_id},
                    )
                elif req.minimum_staff >= 0 and req.minimum_staff > req.maximum_staff:
                    _add_issue(
                        issues,
                        code="COVERAGE_MIN_EXCEEDS_MAX",
                        severity="ERROR",
                        category="COVERAGE",
                        message=(
                            f"Coverage requirement '{req.coverage_requirement_id}' for ({brand_id}, {process_id}) "
                            f"has minimum_staff={req.minimum_staff} > maximum_staff={req.maximum_staff}."
                        ),
                        is_blocking=True,
                        brand_id=brand_id,
                        process_id=process_id,
                        details={
                            "coverage_requirement_id": req.coverage_requirement_id,
                            "minimum_staff": req.minimum_staff,
                            "maximum_staff": req.maximum_staff,
                        },
                    )

            if (
                req.required_hours_per_employee <= 0
                or req.required_minutes_per_employee <= 0
                or req.required_hours_per_employee > 24.0
            ):
                _add_issue(
                    issues,
                    code="INVALID_COVERAGE_HOURS",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Coverage requirement '{req.coverage_requirement_id}' for ({brand_id}, {process_id}) "
                        f"has invalid required_hours_per_employee={req.required_hours_per_employee} "
                        f"({req.required_minutes_per_employee}m). Must be in (0, 24]."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    details={"coverage_requirement_id": req.coverage_requirement_id},
                )
            elif (
                max_shift_net_mins is not None
                and req.minimum_staff > 0
                and req.required_minutes_per_employee > max_shift_net_mins
            ):
                _add_issue(
                    issues,
                    code="COVERAGE_HOURS_EXCEED_MAX_SHIFT",
                    severity="ERROR",
                    category="COVERAGE",
                    message=(
                        f"Coverage requirement '{req.coverage_requirement_id}' for ({brand_id}, {process_id}) "
                        f"requires {req.required_minutes_per_employee}m per employee, exceeding the longest "
                        f"active shift net duration ({max_shift_net_mins}m)."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    details={
                        "coverage_requirement_id": req.coverage_requirement_id,
                        "required_minutes": req.required_minutes_per_employee,
                        "max_shift_net_minutes": max_shift_net_mins,
                    },
                )


def _validate_assignments_and_config_completeness(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Validate assignment presence, process rule/coverage pairing, and operating day coverage."""
    if not data.assignments:
        _add_issue(
            issues,
            code="NO_ACTIVE_ASSIGNMENTS",
            severity="ERROR",
            category="ASSIGNMENT",
            message="No active employee brand/process assignments loaded for scheduling period.",
            is_blocking=True,
        )

    for emp_id in sorted(data.employees.keys()):
        has_period_eligibility = bool(data.eligible_brand_processes.get(emp_id))
        has_any_day_eligibility = any(
            bool(data.daily_eligibility.get((emp_id, d)))
            for d in data.dates
        )
        if not has_period_eligibility or not has_any_day_eligibility:
            _add_issue(
                issues,
                code="EMPLOYEE_MISSING_ASSIGNMENTS",
                severity="WARNING",
                category="ASSIGNMENT",
                message=(
                    f"Employee {emp_id} has no active brand/process assignments during "
                    f"{data.start_date}..{data.end_date}. Employee cannot be allocated to any process."
                ),
                is_blocking=False,
                employee_id=emp_id,
            )

    all_configured_bps = sorted(set(data.working_rules.keys()) | set(data.coverage_requirements.keys()))
    for brand_id, process_id in all_configured_bps:
        has_wr = bool(data.working_rules.get((brand_id, process_id)))
        has_cov = bool(data.coverage_requirements.get((brand_id, process_id)))
        if has_cov and not has_wr:
            _add_issue(
                issues,
                code="MISSING_WORKING_RULE",
                severity="ERROR",
                category="CONFIGURATION",
                message=(
                    f"Brand/process ({brand_id}, {process_id}) defines coverage requirements "
                    "but has no active process_working_rules record."
                ),
                is_blocking=True,
                brand_id=brand_id,
                process_id=process_id,
            )
        if has_wr and not has_cov:
            _add_issue(
                issues,
                code="MISSING_COVERAGE_REQUIREMENT",
                severity="ERROR",
                category="CONFIGURATION",
                message=(
                    f"Brand/process ({brand_id}, {process_id}) defines process working rules "
                    "but has no active coverage_requirements record."
                ),
                is_blocking=True,
                brand_id=brand_id,
                process_id=process_id,
            )

    # Check assignments pointing to brand/process pairs with missing rule/coverage config
    assigned_bps = sorted({(a.brand_id, a.process_id) for a in data.assignments})
    for brand_id, process_id in assigned_bps:
        if (
            brand_id in data.brands
            and process_id in data.processes
            and (brand_id, process_id) not in data.working_rules
            and (brand_id, process_id) not in data.coverage_requirements
        ):
            _add_issue(
                issues,
                code="ASSIGNMENT_MISSING_PROCESS_CONFIG",
                severity="WARNING",
                category="CONFIGURATION",
                message=(
                    f"Active assignments exist for ({brand_id}, {process_id}), but neither "
                    "working rules nor coverage requirements are configured."
                ),
                is_blocking=False,
                brand_id=brand_id,
                process_id=process_id,
            )

    # Check every operating day has coverage config and at least warn if zero eligible staff exist
    for d in data.dates:
        for brand_id, process_id in sorted(data.operating_processes.get(d, set())):
            cov = data.daily_coverage.get((brand_id, process_id, d))
            if cov is None:
                _add_issue(
                    issues,
                    code="MISSING_COVERAGE_FOR_OPERATING_DATE",
                    severity="ERROR",
                    category="CONFIGURATION",
                    message=(
                        f"Operating brand/process ({brand_id}, {process_id}) on {d} has no effective "
                        "coverage requirement for that date."
                    ),
                    is_blocking=True,
                    brand_id=brand_id,
                    process_id=process_id,
                    conflict_date=d,
                )
            else:
                min_staff = cov[0]
                if min_staff > 0:
                    eligible_count = sum(
                        1
                        for emp_id in data.employees
                        if (brand_id, process_id) in data.daily_eligibility.get((emp_id, d), set())
                    )
                    if eligible_count == 0:
                        _add_issue(
                            issues,
                            code="PROCESS_NO_ELIGIBLE_EMPLOYEES",
                            severity="WARNING",
                            category="ASSIGNMENT",
                            message=(
                                f"Operating brand/process ({brand_id}, {process_id}) on {d} requires "
                                f"minimum_staff={min_staff}, but zero employees have an active assignment "
                                "for this process on that date."
                            ),
                            is_blocking=False,
                            brand_id=brand_id,
                            process_id=process_id,
                            conflict_date=d,
                            details={"minimum_staff": min_staff, "eligible_count": 0},
                        )


def _surface_data_loader_warnings(
    data: SchedulingInputData,
    issues: List[ValidationIssue],
) -> None:
    """Propagate DataLoader disclosures (overlapping absences, missing historical data)."""
    emitted_codes_emp_date: Set[Tuple[str, Optional[str], Optional[date]]] = {
        (issue.code, issue.employee_id, issue.conflict_date)
        for issue in issues
    }
    emitted_codes_by_emp: Set[Tuple[str, Optional[str]]] = {
        (issue.code, issue.employee_id)
        for issue in issues
    }

    for warning in data.warnings:
        # Authoritative blocking checks already report these when structured records are present
        if warning.code in {"MISSING_WEEKLY_OFF_POLICY", "MISSING_EMPLOYEE_CAPACITY"}:
            continue
        if warning.code == "OVERLAPPING_EMPLOYEE_CAPACITY" and (
            ("OVERLAPPING_EMPLOYEE_CAPACITY", warning.employee_id) in emitted_codes_by_emp
        ):
            continue
        if warning.code == "OVERLAPPING_WEEKLY_OFF_POLICIES" and (
            ("OVERLAPPING_WEEKLY_OFF_POLICIES", warning.employee_id) in emitted_codes_by_emp
        ):
            continue
        if warning.code == "INVALID_ASSIGNMENT_REFERENCE" and (
            ("INVALID_ASSIGNMENT_REFERENCE", warning.employee_id) in emitted_codes_by_emp
        ):
            continue

        if warning.code == "OVERLAPPING_ABSENCE_RECORDS":
            key = ("OVERLAPPING_ABSENCE_RECORDS", warning.employee_id, warning.conflict_date)
            if key in emitted_codes_emp_date:
                continue
            emitted_codes_emp_date.add(key)
            _add_issue(
                issues,
                code="OVERLAPPING_ABSENCE_RECORDS",
                severity="WARNING",
                category="ABSENCE",
                message=warning.message,
                is_blocking=False,
                employee_id=warning.employee_id,
                conflict_date=warning.conflict_date,
            )
        else:
            category = "HISTORICAL" if "HISTORICAL" in warning.code else "DATA_LOADER"
            _add_issue(
                issues,
                code=warning.code,
                severity=warning.severity,
                category=category,
                message=warning.message,
                is_blocking=(warning.severity == "ERROR"),
                employee_id=warning.employee_id,
                conflict_date=warning.conflict_date,
            )

    # Also inspect AbsenceRecord.overlapping_source_ids for synthetic fixtures without warnings
    for (emp_id, work_date), abs_rec in sorted(data.absences.items()):
        if abs_rec.overlapping_source_ids:
            key = ("OVERLAPPING_ABSENCE_RECORDS", emp_id, work_date)
            if key not in emitted_codes_emp_date:
                emitted_codes_emp_date.add(key)
                all_ids = [abs_rec.source_id, *abs_rec.overlapping_source_ids]
                _add_issue(
                    issues,
                    code="OVERLAPPING_ABSENCE_RECORDS",
                    severity="WARNING",
                    category="ABSENCE",
                    message=(
                        f"Employee {emp_id} has overlapping absence records on {work_date} "
                        f"({', '.join(all_ids)}). Precedence applied: {abs_rec.absence_type} ({abs_rec.source_id})."
                    ),
                    is_blocking=False,
                    employee_id=emp_id,
                    conflict_date=work_date,
                    details={"winner_source_id": abs_rec.source_id, "overlapping_source_ids": list(abs_rec.overlapping_source_ids)},
                )


# =============================================================================
# PUBLIC VALIDATION ENTRY POINT
# =============================================================================

def validate_scheduling_data(data: SchedulingInputData) -> PreSolverValidationResult:
    """
    Validate loaded SchedulingInputData prior to CP-SAT model construction.

    Performs read-only checks over all loaded structures without mutating inputs
    or executing redundant database queries.
    """
    issues: List[ValidationIssue] = []

    _validate_required_master_config(data, issues)
    _validate_references(data, issues)
    _validate_shifts_and_rest(data, issues)
    _validate_capacities(data, issues)
    _validate_weekly_off_policies(data, issues)
    _validate_effective_date_overlaps(data, issues)
    _validate_coverage_values(data, issues)
    _validate_assignments_and_config_completeness(data, issues)
    _surface_data_loader_warnings(data, issues)

    has_blocking = any(issue.is_blocking for issue in issues)
    return PreSolverValidationResult(
        is_valid=not has_blocking,
        can_solve=not has_blocking,
        issues=issues,
    )

