"""Conflict & Result Mapping Layer for DataStraw Smart Roster (Module 3 Step 7).

Combines Step 2 scheduling inputs (`SchedulingInputData`), Step 5 solver execution
results (`RosterSolveResult`), and Step 6 independent validation findings
(`IndependentValidationResult`) into a unified, application-ready mapped result
aligned with PostgreSQL roster lifecycle semantics — without modifying DB state
or implementing persistence/APIs yet.

Key Design Guarantees:
- Reuses Step 4/5/6 domain dataclasses without duplicating business math.
- Preserves solver execution status/stages separately from independent validation status.
- Deduplicates conflicts reported across multiple stages (data loader, pre-solver,
  model builder, solver diagnostics, and independent validator) while merging source
  stage attribution cleanly.
- Clearly classifies conflicts into four distinct categories:
  1. HARD_CONSTRAINT_ERROR
  2. DIAGNOSTIC_SHORTAGE
  3. WARNING
  4. PREFERENCE
- Enforces publishability gates strictly: DIAGNOSTIC rosters, unvalidated rosters,
  and rosters with any hard-constraint error or diagnostic shortage are NEVER marked
  publishable.
- Keeps all pending holiday replacement-off requirements `PENDING_MANAGER_SELECTION`.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.solver.data_loader import (
    CoverageRequirementData,
    PreferenceData,
    SchedulingInputData,
    WorkingRuleData,
)
from app.solver.independent_validator import IndependentValidationResult
from app.solver.lexicographic_solver import (
    ExtractedCoverageShortage,
    RosterSolveResult,
    SolverStatistics,
    StageExecutionResult,
)
from app.solver.model_builder import (
    EmployeeWeeklyOffLedger,
    ProposedReplacementOffRequirement,
)
from app.solver.pre_solver_validator import PreSolverValidationResult, ValidationIssue


# =============================================================================
# CONSTANTS
# =============================================================================

CONFLICT_CATEGORIES = {
    "HARD_CONSTRAINT_ERROR",
    "DIAGNOSTIC_SHORTAGE",
    "WARNING",
    "PREFERENCE",
}

_SEVERITY_RANK = {
    "INFO": 1,
    "WARNING": 2,
    "ERROR": 3,
    "CRITICAL": 4,
}

_VALID_STATUSES = {"OPTIMAL", "FEASIBLE"}
MAX_CONFLICT_CODE_LENGTH = 50


# =============================================================================
# APPLICATION-READY MAPPED DATA STRUCTURES
# =============================================================================

@dataclass
class MappedDaySchedule:
    """Enriched daily employee schedule aligned with `roster_day_schedules`."""

    employee_id: str
    employee_code: str
    full_name: str
    pod_id: Optional[str]
    work_date: date
    status: str  # WORK, WEEKLY_OFF, LEAVE, COMP_OFF, HOLIDAY, UNAVAILABLE, UNSCHEDULED
    shift_id: Optional[str] = None
    shift_code: Optional[str] = None
    shift_name: Optional[str] = None
    assigned_hours: float = 0.0
    assigned_minutes: int = 0
    shift_net_hours: float = 0.0
    shift_net_minutes: int = 0
    buffer_hours: float = 0.0
    buffer_minutes: int = 0
    absence_source_id: Optional[str] = None
    has_conflict: bool = False


@dataclass
class MappedRosterAssignment:
    """Enriched brand/process/shift allocation aligned with `roster_assignments`."""

    employee_id: str
    employee_code: str
    full_name: str
    pod_id: Optional[str]
    work_date: date
    brand_id: str
    brand_code: str
    brand_name: str
    process_id: str
    process_code: str
    process_name: str
    shift_id: str
    shift_code: Optional[str]
    shift_name: Optional[str]
    assignment_status: str = "WORK"
    assigned_hours: float = 0.0
    assigned_minutes: int = 0
    is_backup: bool = False
    role_label: str = "PRIMARY"
    is_manual_override: bool = False


@dataclass
class MappedCoverageResult:
    """Daily staffing coverage evaluation per brand/process/date."""

    brand_id: str
    brand_code: str
    brand_name: str
    process_id: str
    process_code: str
    process_name: str
    work_date: date
    is_operating: bool
    minimum_staff: int
    maximum_staff: Optional[int]
    assigned_staff: int
    assigned_employee_ids: List[str] = field(default_factory=list)
    required_hours_per_employee: float = 0.0
    shortage_headcount: int = 0
    overstaffed_headcount: int = 0
    coverage_status: str = "MET"  # MET, UNDERSTAFFED, OVERSTAFFED, CLOSED


@dataclass
class EmployeeWorkloadSummary:
    """Per-employee period summary combining schedules, shifts, buffer hours, and preferences."""

    employee_id: str
    employee_code: str
    full_name: str
    pod_id: Optional[str]
    work_days: int = 0
    weekly_off_days: int = 0
    holiday_days: int = 0
    leave_days: int = 0
    comp_off_days: int = 0
    unavailable_days: int = 0
    unscheduled_days: int = 0
    total_shift_net_hours: float = 0.0
    total_allocated_workload_hours: float = 0.0
    total_buffer_hours: float = 0.0
    total_process_allocations: int = 0
    backup_allocation_count: int = 0
    shift_counts: Dict[str, int] = field(default_factory=dict)
    preferences_evaluated: int = 0
    preferences_satisfied: int = 0
    preferences_unmet: int = 0


@dataclass
class MappedReplacementOffRequirement:
    """Enriched pending holiday replacement-off requirement awaiting manager selection."""

    employee_id: str
    employee_code: str
    full_name: str
    holiday_date: date
    holiday_id: Optional[str]
    holiday_name: Optional[str]
    status: str = "PENDING_MANAGER_SELECTION"
    auto_approved_comp_off: bool = False
    is_carried_over: bool = False
    eligible_candidate_dates: List[date] = field(default_factory=list)
    requires_carry_forward_review: bool = False
    reason: str = "PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF"
    validation_checks_required: Tuple[str, ...] = ()
    obligation_id: Optional[int] = None
    selected_replacement_date: Optional[date] = None


@dataclass
class MappedPreferenceOutcome:
    """Evaluation of an active EmployeePreference against the solved daily roster."""

    preference_id: str
    employee_id: str
    preference_type: str
    target_date: Optional[date]
    weekday: Optional[int]
    preferred_shift_id: Optional[str]
    weight: int
    satisfied: bool
    actual_status: Optional[str] = None
    actual_shift_id: Optional[str] = None
    message: str = ""


@dataclass
class MappedConflict:
    """Unified, deduplicated conflict record aligned with `roster_conflicts`."""

    conflict_code: str
    conflict_category: str  # HARD_CONSTRAINT_ERROR, DIAGNOSTIC_SHORTAGE, WARNING, PREFERENCE
    severity: str  # INFO, WARNING, ERROR, CRITICAL
    message: str
    resolution_status: str = "OPEN"  # OPEN, ACKNOWLEDGED, RESOLVED, WAIVED
    employee_id: Optional[str] = None
    conflict_date: Optional[date] = None
    brand_id: Optional[str] = None
    process_id: Optional[str] = None
    shift_id: Optional[str] = None
    required_value: Optional[float] = None
    actual_value: Optional[float] = None
    source_stages: List[str] = field(default_factory=list)
    details: Optional[Dict[str, Any]] = None


@dataclass
class MappedResultSummary:
    """High-level counts across schedules, coverage, conflicts, preferences, and replacement offs."""

    num_employees: int = 0
    num_dates: int = 0
    total_day_schedules: int = 0
    status_counts: Dict[str, int] = field(default_factory=dict)
    total_assignments: int = 0
    primary_assignments: int = 0
    backup_assignments: int = 0
    temporary_assignments: int = 0
    operating_coverage_slots: int = 0
    coverage_met_slots: int = 0
    coverage_understaffed_slots: int = 0
    coverage_overstaffed_slots: int = 0
    total_shortage_headcount: int = 0
    total_conflicts: int = 0
    hard_error_count: int = 0
    diagnostic_shortage_count: int = 0
    warning_count: int = 0
    preference_conflict_count: int = 0
    pending_replacement_offs_count: int = 0
    preferences_evaluated: int = 0
    preferences_satisfied: int = 0
    preferences_unmet: int = 0


@dataclass
class MappedRosterResult:
    """Complete application-ready roster result combining Steps 2, 5, and 6 (non-persisted)."""

    year: int
    month: int
    start_date: date
    end_date: date
    mode: str

    # Lifecycle & Publishability Summary
    recommended_run_status: str  # OPTIMAL, FEASIBLE, INFEASIBLE, FAILED (DB roster_runs.status)
    is_valid: bool
    is_publishable: bool
    publishability_reason: str

    # Step 5 Solver Status & Optimization Telemetry (preserved cleanly)
    solver_status: str
    has_solution: bool
    solver_feasible: bool
    solver_optimal: bool
    objective_value: Optional[float]
    runtime_seconds: float
    stage_results: List[StageExecutionResult] = field(default_factory=list)
    solver_statistics: SolverStatistics = field(default_factory=SolverStatistics)

    # Step 6 Independent Validation Status (preserved separately)
    validation_status: str = "NOT_VALIDATED"  # PASSED, PASSED_WITH_WARNINGS, FAILED, NOT_VALIDATED
    independent_validation_completed: bool = False
    validation_error_count: int = 0
    validation_warning_count: int = 0
    validation_info_count: int = 0

    # Mapped Roster Outputs
    day_schedules: List[MappedDaySchedule] = field(default_factory=list)
    assignments: List[MappedRosterAssignment] = field(default_factory=list)
    coverage_results: List[MappedCoverageResult] = field(default_factory=list)
    coverage_shortages: List[ExtractedCoverageShortage] = field(default_factory=list)
    employee_workloads: Dict[str, EmployeeWorkloadSummary] = field(default_factory=dict)
    weekly_off_ledgers: Dict[str, EmployeeWeeklyOffLedger] = field(default_factory=dict)
    replacement_off_requirements: List[MappedReplacementOffRequirement] = field(default_factory=list)
    preference_outcomes: List[MappedPreferenceOutcome] = field(default_factory=list)
    conflicts: List[MappedConflict] = field(default_factory=list)
    summary: MappedResultSummary = field(default_factory=MappedResultSummary)

    @property
    def hard_constraint_errors(self) -> List[MappedConflict]:
        """Return all mapped hard-constraint errors."""
        return [c for c in self.conflicts if c.conflict_category == "HARD_CONSTRAINT_ERROR"]

    @property
    def diagnostic_shortages(self) -> List[MappedConflict]:
        """Return all mapped diagnostic staffing shortages."""
        return [c for c in self.conflicts if c.conflict_category == "DIAGNOSTIC_SHORTAGE"]

    @property
    def warnings(self) -> List[MappedConflict]:
        """Return all mapped non-blocking operational/historical/mode warnings."""
        return [c for c in self.conflicts if c.conflict_category == "WARNING"]

    @property
    def preference_conflicts(self) -> List[MappedConflict]:
        """Return all mapped unmet employee preference items."""
        return [c for c in self.conflicts if c.conflict_category == "PREFERENCE"]


# =============================================================================
# INTERNAL MAPPING HELPERS
# =============================================================================

def _resolve_active_rule(
    data: SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> Optional[WorkingRuleData]:
    for r in data.working_rules.get((brand_id, process_id), []):
        if r.effective_from <= d and (r.effective_to is None or r.effective_to >= d):
            return r
    return None


def _resolve_active_coverage(
    data: SchedulingInputData,
    brand_id: str,
    process_id: str,
    d: date,
) -> Optional[CoverageRequirementData]:
    for c in data.coverage_requirements.get((brand_id, process_id), []):
        if c.effective_from <= d and (c.effective_to is None or c.effective_to >= d):
            return c
    return None


def _truncate_code(code: str) -> str:
    return code[:MAX_CONFLICT_CODE_LENGTH]


def _normalize_conflict_key(
    conflict: MappedConflict,
) -> Tuple[str, str, Optional[str], Optional[date], Optional[str], Optional[str], Optional[str]]:
    return (
        conflict.conflict_code,
        conflict.conflict_category,
        conflict.employee_id,
        conflict.conflict_date,
        conflict.brand_id,
        conflict.process_id,
        conflict.shift_id,
    )


def _merge_conflict(
    registry: Dict[Tuple[str, str, Optional[str], Optional[date], Optional[str], Optional[str], Optional[str]], MappedConflict],
    ordered_keys: List[Tuple[str, str, Optional[str], Optional[date], Optional[str], Optional[str], Optional[str]]],
    conflict: MappedConflict,
) -> None:
    """Insert or deduplicate MappedConflict by canonical key while preserving source provenance."""
    conflict.conflict_code = _truncate_code(conflict.conflict_code)
    key = _normalize_conflict_key(conflict)
    if key not in registry:
        registry[key] = conflict
        ordered_keys.append(key)
        return

    existing = registry[key]
    for st in conflict.source_stages:
        if st not in existing.source_stages:
            existing.source_stages.append(st)
    if _SEVERITY_RANK.get(conflict.severity, 0) > _SEVERITY_RANK.get(existing.severity, 0):
        existing.severity = conflict.severity
    if existing.required_value is None and conflict.required_value is not None:
        existing.required_value = conflict.required_value
    if existing.actual_value is None and conflict.actual_value is not None:
        existing.actual_value = conflict.actual_value
    if conflict.details:
        merged_details = dict(existing.details or {})
        merged_details.update(conflict.details)
        existing.details = merged_details


def _map_day_schedules_and_assignments(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
) -> Tuple[List[MappedDaySchedule], List[MappedRosterAssignment]]:
    """Enrich extracted schedules and assignments with employee, brand, process, and shift names."""
    mapped_schedules: List[MappedDaySchedule] = []
    for ds in sorted(solve_result.day_schedules, key=lambda x: (x.employee_id, x.work_date)):
        emp = data.employees.get(ds.employee_id)
        sh = data.shifts.get(ds.shift_id) if ds.shift_id else None
        mapped_schedules.append(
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
                assigned_hours=ds.assigned_hours,
                assigned_minutes=ds.assigned_minutes,
                shift_net_hours=ds.shift_net_hours,
                shift_net_minutes=ds.shift_net_minutes,
                buffer_hours=ds.buffer_hours,
                buffer_minutes=ds.buffer_minutes,
                absence_source_id=ds.absence_source_id,
            )
        )

    mapped_assignments: List[MappedRosterAssignment] = []
    for asg in sorted(
        solve_result.assignments,
        key=lambda x: (x.work_date, x.employee_id, x.brand_id, x.process_id),
    ):
        emp = data.employees.get(asg.employee_id)
        br = data.brands.get(asg.brand_id)
        pr = data.processes.get(asg.process_id)
        sh = data.shifts.get(asg.shift_id) if asg.shift_id else None
        mapped_assignments.append(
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
                assigned_hours=asg.assigned_hours,
                assigned_minutes=asg.assigned_minutes,
                is_backup=asg.is_backup,
                role_label=asg.assignment_role or ("BACKUP" if asg.is_backup else "PRIMARY"),
                is_manual_override=False,
            )
        )

    return mapped_schedules, mapped_assignments


def _map_coverage_results(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    mapped_assignments: List[MappedRosterAssignment],
) -> List[MappedCoverageResult]:
    """Build per-date brand/process coverage evaluation results when a solution exists."""
    if not solve_result.has_solution or solve_result.status not in _VALID_STATUSES:
        return []

    assigned_by_slot: Dict[Tuple[str, str, date], Set[str]] = {}
    for asg in mapped_assignments:
        assigned_by_slot.setdefault((asg.brand_id, asg.process_id, asg.work_date), set()).add(
            asg.employee_id
        )

    all_bps = sorted(set(data.working_rules.keys()) | set(data.coverage_requirements.keys()))
    results: List[MappedCoverageResult] = []
    for d in data.dates:
        for brand_id, process_id in all_bps:
            br = data.brands.get(brand_id)
            pr = data.processes.get(process_id)
            rule = _resolve_active_rule(data, brand_id, process_id, d)
            cov = _resolve_active_coverage(data, brand_id, process_id, d)

            is_operating = False
            if (
                br is not None
                and br.active
                and pr is not None
                and pr.active
                and rule is not None
                and bool(rule.weekdays.get(d.weekday(), False))
            ):
                is_operating = (rule.public_holiday_policy == "WORK") if (d in data.public_holidays) else True

            emp_ids = sorted(assigned_by_slot.get((brand_id, process_id, d), set()))
            assigned_count = len(emp_ids)

            if not is_operating:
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
                        assigned_staff=assigned_count,
                        assigned_employee_ids=emp_ids,
                        required_hours_per_employee=0.0,
                        shortage_headcount=0,
                        overstaffed_headcount=assigned_count,
                        coverage_status="OVERSTAFFED" if assigned_count > 0 else "CLOSED",
                    )
                )
                continue

            min_staff = cov.minimum_staff if cov else 0
            max_staff = cov.maximum_staff if cov else None
            req_hours = cov.required_hours_per_employee if cov else 0.0
            shortage = max(0, min_staff - assigned_count)
            over = max(0, assigned_count - max_staff) if max_staff is not None else 0
            if shortage > 0:
                cov_status = "UNDERSTAFFED"
            elif over > 0:
                cov_status = "OVERSTAFFED"
            else:
                cov_status = "MET"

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
                    assigned_staff=assigned_count,
                    assigned_employee_ids=emp_ids,
                    required_hours_per_employee=req_hours,
                    shortage_headcount=shortage,
                    overstaffed_headcount=over,
                    coverage_status=cov_status,
                )
            )
    return results


def _evaluate_preferences(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    mapped_schedules: List[MappedDaySchedule],
) -> List[MappedPreferenceOutcome]:
    """Evaluate active employee preferences against the solved daily schedule."""
    if not solve_result.has_solution or solve_result.status not in _VALID_STATUSES:
        return []

    schedule_by_emp_date = {(ds.employee_id, ds.work_date): ds for ds in mapped_schedules}
    date_set = set(data.dates)
    outcomes: List[MappedPreferenceOutcome] = []

    for pref in data.preferences:
        if pref.employee_id not in data.employees:
            continue
        if pref.specific_date is not None:
            target_dates = [pref.specific_date] if pref.specific_date in date_set else []
        elif pref.weekday is not None:
            target_dates = [d for d in data.dates if d.weekday() == pref.weekday]
        else:
            target_dates = list(data.dates)

        for d in target_dates:
            if data.get_absence(pref.employee_id, d) is not None:
                continue
            ds = schedule_by_emp_date.get((pref.employee_id, d))
            if ds is None:
                continue

            if pref.preference_type == "PREFERRED_OFF":
                satisfied = (ds.status != "WORK")
                msg = (
                    f"Employee {pref.employee_id} preferred off on {d} (weight={pref.weight}), "
                    f"but was assigned shift '{ds.shift_id}'."
                    if not satisfied
                    else f"Employee {pref.employee_id} preferred off on {d} was honored ({ds.status})."
                )
            elif pref.preference_type == "PREFERRED_WORK":
                satisfied = (ds.status == "WORK")
                msg = (
                    f"Employee {pref.employee_id} preferred work on {d} (weight={pref.weight}), "
                    f"but status is '{ds.status}'."
                    if not satisfied
                    else f"Employee {pref.employee_id} preferred work on {d} was honored."
                )
            elif pref.preference_type == "PREFERRED_SHIFT":
                if ds.status != "WORK":
                    continue  # Shift preference only constrains worked shifts
                satisfied = (ds.shift_id == pref.preferred_shift_id)
                msg = (
                    f"Employee {pref.employee_id} preferred shift '{pref.preferred_shift_id}' on {d} "
                    f"(weight={pref.weight}), but received '{ds.shift_id}'."
                    if not satisfied
                    else f"Employee {pref.employee_id} preferred shift '{pref.preferred_shift_id}' on {d} honored."
                )
            else:
                continue

            outcomes.append(
                MappedPreferenceOutcome(
                    preference_id=pref.preference_id,
                    employee_id=pref.employee_id,
                    preference_type=pref.preference_type,
                    target_date=d,
                    weekday=pref.weekday,
                    preferred_shift_id=pref.preferred_shift_id,
                    weight=pref.weight,
                    satisfied=satisfied,
                    actual_status=ds.status,
                    actual_shift_id=ds.shift_id,
                    message=msg,
                )
            )
    return outcomes


def _build_employee_workloads(
    data: SchedulingInputData,
    mapped_schedules: List[MappedDaySchedule],
    mapped_assignments: List[MappedRosterAssignment],
    preference_outcomes: List[MappedPreferenceOutcome],
) -> Dict[str, EmployeeWorkloadSummary]:
    """Aggregate per-employee schedule statuses, shift hours, buffer hours, and preferences."""
    workloads: Dict[str, EmployeeWorkloadSummary] = {}
    for emp_id, emp in sorted(data.employees.items()):
        workloads[emp_id] = EmployeeWorkloadSummary(
            employee_id=emp_id,
            employee_code=emp.employee_code,
            full_name=emp.full_name,
            pod_id=emp.pod_id,
        )

    for ds in mapped_schedules:
        w = workloads.get(ds.employee_id)
        if w is None:
            continue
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

    for asg in mapped_assignments:
        w = workloads.get(asg.employee_id)
        if w is not None:
            w.total_process_allocations += 1
            if asg.is_backup:
                w.backup_allocation_count += 1

    for pref_out in preference_outcomes:
        w = workloads.get(pref_out.employee_id)
        if w is not None:
            w.preferences_evaluated += 1
            if pref_out.satisfied:
                w.preferences_satisfied += 1
            else:
                w.preferences_unmet += 1

    return workloads


def _collect_and_deduplicate_conflicts(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    validation_result: Optional[IndependentValidationResult],
    pre_solver_result: Optional[PreSolverValidationResult],
    preference_outcomes: List[MappedPreferenceOutcome],
) -> Tuple[List[MappedConflict], Set[Tuple[str, date]]]:
    """Collect, categorize, and deduplicate all errors, diagnostic shortages, warnings, and preferences."""
    registry: Dict[Tuple[str, str, Optional[str], Optional[date], Optional[str], Optional[str], Optional[str]], MappedConflict] = {}
    ordered_keys: List[Tuple[str, str, Optional[str], Optional[date], Optional[str], Optional[str], Optional[str]]] = []

    # Track diagnostic shortage keys so correlated COVERAGE_UNDERSTAFFED from independent validator
    # merges cleanly into a single DIAGNOSTIC_SHORTAGE conflict instead of emitting duplicates.
    diagnostic_shortage_index: Dict[Tuple[str, str, date], ExtractedCoverageShortage] = {}
    if solve_result.mode == "DIAGNOSTIC":
        for sh in solve_result.coverage_shortages:
            diagnostic_shortage_index[(sh.brand_id, sh.process_id, sh.work_date)] = sh
            _merge_conflict(
                registry,
                ordered_keys,
                MappedConflict(
                    conflict_code="COVERAGE_SHORTAGE_HEADCOUNT",
                    conflict_category="DIAGNOSTIC_SHORTAGE",
                    severity=sh.severity,
                    message=(
                        f"Diagnostic shortage on {sh.work_date} for ({sh.brand_id}, {sh.process_id}): "
                        f"required {sh.required_min_staff}, assigned {sh.assigned_staff}, short by {sh.shortage_headcount}."
                    ),
                    resolution_status="OPEN",
                    brand_id=sh.brand_id,
                    process_id=sh.process_id,
                    conflict_date=sh.work_date,
                    required_value=float(sh.required_min_staff),
                    actual_value=float(sh.assigned_staff),
                    source_stages=["solver_diagnostic"],
                    details={"shortage_headcount": sh.shortage_headcount},
                ),
            )

    def _add_validation_issue(issue: ValidationIssue, source_stage: str) -> None:
        # Avoid duplicate shortage conflict when DIAGNOSTIC shortage is already accurately declared
        if (
            issue.code == "COVERAGE_UNDERSTAFFED"
            and solve_result.mode == "DIAGNOSTIC"
            and issue.brand_id is not None
            and issue.process_id is not None
            and issue.conflict_date is not None
            and (issue.brand_id, issue.process_id, issue.conflict_date) in diagnostic_shortage_index
        ):
            sh = diagnostic_shortage_index[(issue.brand_id, issue.process_id, issue.conflict_date)]
            det = issue.details or {}
            if det.get("shortage_headcount") == sh.shortage_headcount:
                _merge_conflict(
                    registry,
                    ordered_keys,
                    MappedConflict(
                        conflict_code="COVERAGE_SHORTAGE_HEADCOUNT",
                        conflict_category="DIAGNOSTIC_SHORTAGE",
                        severity="ERROR",
                        message=issue.message,
                        brand_id=issue.brand_id,
                        process_id=issue.process_id,
                        conflict_date=issue.conflict_date,
                        required_value=float(sh.required_min_staff),
                        actual_value=float(sh.assigned_staff),
                        source_stages=[source_stage],
                    ),
                )
                return

        if issue.is_blocking:
            category = "HARD_CONSTRAINT_ERROR"
            severity = issue.severity if issue.severity in {"ERROR", "CRITICAL"} else "ERROR"
        else:
            category = "WARNING"
            severity = "WARNING" if issue.severity in {"WARNING", "INFO"} else issue.severity

        det = issue.details or {}
        req_val = det.get("required_min_staff") or det.get("maximum_staff")
        act_val = det.get("assigned_staff")

        _merge_conflict(
            registry,
            ordered_keys,
            MappedConflict(
                conflict_code=issue.code,
                conflict_category=category,
                severity=severity,
                message=issue.message,
                employee_id=issue.employee_id,
                conflict_date=issue.conflict_date,
                brand_id=issue.brand_id,
                process_id=issue.process_id,
                shift_id=issue.shift_id,
                required_value=float(req_val) if req_val is not None else None,
                actual_value=float(act_val) if act_val is not None else None,
                source_stages=[source_stage],
                details=issue.details,
            ),
        )

    # Map optional pre-solver warnings/errors if provided
    if pre_solver_result is not None:
        for issue in pre_solver_result.issues:
            _add_validation_issue(issue, "pre_solver_validator")

    # Map Step 2 / Step 4 historical/absence warnings not already mapped
    for warn in data.warnings:
        is_err = warn.severity == "ERROR"
        _merge_conflict(
            registry,
            ordered_keys,
            MappedConflict(
                conflict_code=warn.code,
                conflict_category="HARD_CONSTRAINT_ERROR" if is_err else "WARNING",
                severity="ERROR" if is_err else "WARNING",
                message=warn.message,
                employee_id=warn.employee_id,
                conflict_date=warn.conflict_date,
                source_stages=["data_loader"],
            ),
        )

    for hist_warn in solve_result.historical_capacity_warnings:
        _add_validation_issue(hist_warn, "model_builder")

    # Step 6 independent validation (authoritative post-solve checks)
    if validation_result is None:
        _merge_conflict(
            registry,
            ordered_keys,
            MappedConflict(
                conflict_code="INDEPENDENT_VALIDATION_MISSING",
                conflict_category="HARD_CONSTRAINT_ERROR",
                severity="ERROR",
                message="Independent roster validation (Step 6) has not completed; roster cannot be published.",
                source_stages=["result_mapper"],
            ),
        )
    else:
        if validation_result.mode != solve_result.mode:
            _merge_conflict(
                registry,
                ordered_keys,
                MappedConflict(
                    conflict_code="VALIDATION_MODE_MISMATCH",
                    conflict_category="HARD_CONSTRAINT_ERROR",
                    severity="ERROR",
                    message=(
                        f"Independent validation mode '{validation_result.mode}' does not match "
                        f"solver mode '{solve_result.mode}'."
                    ),
                    source_stages=["result_mapper"],
                ),
            )
        for issue in validation_result.issues:
            _add_validation_issue(issue, "independent_validator")

    # Surface unmet soft preferences strictly under PREFERENCE category (INFO)
    pref_code_by_type = {
        "PREFERRED_OFF": "PREFERENCE_OFF_UNMET",
        "PREFERRED_WORK": "PREFERENCE_WORK_UNMET",
        "PREFERRED_SHIFT": "PREFERENCE_SHIFT_UNMET",
    }
    for pref_out in preference_outcomes:
        if pref_out.satisfied:
            continue
        _merge_conflict(
            registry,
            ordered_keys,
            MappedConflict(
                conflict_code=pref_code_by_type.get(pref_out.preference_type, "PREFERENCE_UNMET"),
                conflict_category="PREFERENCE",
                severity="INFO",
                message=pref_out.message,
                employee_id=pref_out.employee_id,
                conflict_date=pref_out.target_date,
                shift_id=pref_out.preferred_shift_id,
                source_stages=["preference_evaluator"],
                details={
                    "preference_id": pref_out.preference_id,
                    "weight": pref_out.weight,
                    "actual_status": pref_out.actual_status,
                    "actual_shift_id": pref_out.actual_shift_id,
                },
            ),
        )

    conflicts = [registry[k] for k in ordered_keys]
    flagged_emp_dates: Set[Tuple[str, date]] = {
        (c.employee_id, c.conflict_date)
        for c in conflicts
        if c.employee_id is not None
        and c.conflict_date is not None
        and c.conflict_category in {"HARD_CONSTRAINT_ERROR", "DIAGNOSTIC_SHORTAGE"}
    }
    return conflicts, flagged_emp_dates


# =============================================================================
# PUBLIC RESULT MAPPER ENTRY POINT
# =============================================================================

def map_roster_result(
    data: SchedulingInputData,
    solve_result: RosterSolveResult,
    validation_result: Optional[IndependentValidationResult],
    pre_solver_result: Optional[PreSolverValidationResult] = None,
) -> MappedRosterResult:
    """Combine Step 2 inputs, Step 5 solver results, and Step 6 validation into MappedRosterResult.

    Performs zero database persistence or API writes.
    """
    mapped_schedules, mapped_assignments = _map_day_schedules_and_assignments(data, solve_result)
    coverage_results = _map_coverage_results(data, solve_result, mapped_assignments)
    preference_outcomes = _evaluate_preferences(data, solve_result, mapped_schedules)

    conflicts, flagged_emp_dates = _collect_and_deduplicate_conflicts(
        data,
        solve_result,
        validation_result,
        pre_solver_result,
        preference_outcomes,
    )

    for ds in mapped_schedules:
        if (ds.employee_id, ds.work_date) in flagged_emp_dates:
            ds.has_conflict = True

    workloads = _build_employee_workloads(
        data, mapped_schedules, mapped_assignments, preference_outcomes
    )

    # Map replacement-off requirements keeping PENDING_MANAGER_SELECTION intact
    mapped_replacements: List[MappedReplacementOffRequirement] = []
    for req in solve_result.replacement_off_requirements:
        emp = data.employees.get(req.employee_id)
        mapped_replacements.append(
            MappedReplacementOffRequirement(
                employee_id=req.employee_id,
                employee_code=emp.employee_code if emp else req.employee_id,
                full_name=emp.full_name if emp else req.employee_id,
                holiday_date=req.holiday_date,
                holiday_id=req.holiday_id,
                holiday_name=req.holiday_name,
                status=req.status,
                auto_approved_comp_off=req.auto_approved_comp_off,
                is_carried_over=req.is_carried_over,
                eligible_candidate_dates=list(req.eligible_candidate_dates),
                requires_carry_forward_review=req.requires_carry_forward_review,
                reason=req.reason,
                validation_checks_required=req.validation_checks_required,
                obligation_id=req.obligation_id,
                selected_replacement_date=req.selected_replacement_date,
            )
        )

    hard_errors = [c for c in conflicts if c.conflict_category == "HARD_CONSTRAINT_ERROR"]
    diag_shortages = [c for c in conflicts if c.conflict_category == "DIAGNOSTIC_SHORTAGE"]
    warn_list = [c for c in conflicts if c.conflict_category == "WARNING"]
    pref_conflicts = [c for c in conflicts if c.conflict_category == "PREFERENCE"]

    # Determine independent validation flags & publishability gate cleanly
    if validation_result is None:
        independent_validation_completed = False
        validation_status = "NOT_VALIDATED"
        is_valid = False
        val_err_cnt = len(hard_errors) + len(diag_shortages)
        val_warn_cnt = len(warn_list)
        val_info_cnt = len(pref_conflicts)
    else:
        independent_validation_completed = (validation_result.mode == solve_result.mode)
        validation_status = validation_result.validation_status if independent_validation_completed else "FAILED"
        is_valid = (
            independent_validation_completed
            and validation_result.is_valid
            and len(hard_errors) == 0
            and len(diag_shortages) == 0
        )
        val_err_cnt = validation_result.error_count
        val_warn_cnt = validation_result.warning_count
        val_info_cnt = validation_result.info_count

    is_publishable = (
        independent_validation_completed
        and is_valid
        and validation_result is not None
        and validation_result.is_publishable
        and solve_result.mode == "STRICT"
        and solve_result.has_solution
        and solve_result.status in _VALID_STATUSES
        and len(hard_errors) == 0
        and len(diag_shortages) == 0
    )

    if solve_result.mode == "DIAGNOSTIC":
        publishability_reason = "Diagnostic rosters are never publishable."
    elif not independent_validation_completed:
        publishability_reason = (
            validation_result is not None
            and f"Independent validation mode mismatch ({validation_result.mode} != {solve_result.mode})."
        ) or "Independent roster validation has not completed; roster cannot be published."
    elif not is_valid:
        publishability_reason = (
            f"Validation failed with {len(hard_errors)} hard-constraint error(s); roster is not publishable."
        )
    else:
        publishability_reason = validation_result.publishability_reason

    # Map recommended PostgreSQL roster_runs.status cleanly
    if solve_result.status == "INFEASIBLE":
        recommended_run_status = "INFEASIBLE"
    elif solve_result.status in _VALID_STATUSES:
        if solve_result.mode == "STRICT" and not is_valid:
            recommended_run_status = "FAILED"
        else:
            recommended_run_status = solve_result.status
    else:
        recommended_run_status = "FAILED"

    status_counts: Dict[str, int] = {}
    for ds in mapped_schedules:
        status_counts[ds.status] = status_counts.get(ds.status, 0) + 1

    operating_slots = [c for c in coverage_results if c.is_operating]
    summary = MappedResultSummary(
        num_employees=len(data.employees),
        num_dates=len(data.dates),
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
        total_shortage_headcount=sum(s.shortage_headcount for s in solve_result.coverage_shortages),
        total_conflicts=len(conflicts),
        hard_error_count=len(hard_errors),
        diagnostic_shortage_count=len(diag_shortages),
        warning_count=len(warn_list),
        preference_conflict_count=len(pref_conflicts),
        pending_replacement_offs_count=sum(
            1 for r in mapped_replacements if r.status == "PENDING_MANAGER_SELECTION"
        ),
        preferences_evaluated=len(preference_outcomes),
        preferences_satisfied=sum(1 for p in preference_outcomes if p.satisfied),
        preferences_unmet=len(pref_conflicts),
    )

    verified_ledgers = (
        dict(validation_result.verified_weekly_off_ledgers)
        if validation_result is not None and validation_result.verified_weekly_off_ledgers
        else dict(solve_result.weekly_off_ledgers)
    )

    return MappedRosterResult(
        year=data.year,
        month=data.month,
        start_date=data.start_date,
        end_date=data.end_date,
        mode=solve_result.mode,
        recommended_run_status=recommended_run_status,
        is_valid=is_valid,
        is_publishable=is_publishable,
        publishability_reason=publishability_reason,
        solver_status=solve_result.status,
        has_solution=solve_result.has_solution,
        solver_feasible=solve_result.solver_feasible,
        solver_optimal=solve_result.solver_optimal,
        objective_value=solve_result.objective_value,
        runtime_seconds=solve_result.runtime_seconds,
        stage_results=list(solve_result.stage_results),
        solver_statistics=solve_result.statistics,
        validation_status=validation_status,
        independent_validation_completed=independent_validation_completed,
        validation_error_count=val_err_cnt,
        validation_warning_count=val_warn_cnt,
        validation_info_count=val_info_cnt,
        day_schedules=mapped_schedules,
        assignments=mapped_assignments,
        coverage_results=coverage_results,
        coverage_shortages=list(solve_result.coverage_shortages),
        employee_workloads=workloads,
        weekly_off_ledgers=verified_ledgers,
        replacement_off_requirements=mapped_replacements,
        preference_outcomes=preference_outcomes,
        conflicts=conflicts,
        summary=summary,
    )