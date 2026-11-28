"""Sequential Lexicographic CP-SAT Solver Service for DataStraw Smart Roster (Module 3 Step 5).

Executes the CP-SAT model built by Step 4 (`BuiltRosterModel`) across STRICT or
DIAGNOSTIC mode using Google OR-Tools CP-SAT:
- Optional Diagnostic Pre-Stage (Stage 0, DIAGNOSTIC mode only): Minimize total
  mandatory coverage shortages and lock the minimum shortage bound.
- Stage 1: Minimize total assigned shifts across all employees and dates.
- Stage 2: Minimize total backup-role process allocations.
- Stage 3: Minimize total process allocations (prevents buffer-padding).
- Stage 4: Minimize employee preference violation penalties and workload L1 fairness
  deviation while preserving Stages 0-3 bounds.

Key Design Guarantees:
- Never modifies or relaxes hard constraints (H1-H12) in STRICT mode.
- Never marks a DIAGNOSTIC result as publishable (`is_publishable = False` always).
- Handles OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN, and MODEL_INVALID cleanly.
- Warm-starts subsequent lexicographic stages using previous-stage variable hints.
- Extracts canonical daily schedules, process/brand/shift assignments, and
  diagnostic coverage shortages without writing anything to PostgreSQL.
"""

from dataclasses import dataclass, field
from datetime import date
import time
from typing import Any, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from app.solver.model_builder import (
    BuiltRosterModel,
    EmployeeWeeklyOffLedger,
    ProposedReplacementOffRequirement,
)
from app.solver.pre_solver_validator import ValidationIssue


# =============================================================================
# CONSTANTS & STATUS MAPPING
# =============================================================================

_STATUS_NAMES: Dict[int, str] = {
    cp_model.OPTIMAL: "OPTIMAL",
    cp_model.FEASIBLE: "FEASIBLE",
    cp_model.INFEASIBLE: "INFEASIBLE",
    cp_model.UNKNOWN: "UNKNOWN",
    cp_model.MODEL_INVALID: "MODEL_INVALID",
}

_SOLUTION_STATUSES = {"OPTIMAL", "FEASIBLE"}

_STAGE_NAMES: Dict[int, str] = {
    0: "DIAGNOSTIC_SHORTAGE",
    1: "MIN_SHIFTS",
    2: "MIN_BACKUPS",
    3: "MIN_PROCESS_ALLOCATIONS",
    4: "PREFERENCES_AND_FAIRNESS",
}


# =============================================================================
# CONFIGURATION & OUTPUT DATA STRUCTURES
# =============================================================================

@dataclass
class SolverExecutionConfig:
    """Configurable parameters for sequential CP-SAT solver execution."""

    max_time_in_seconds: float = 60.0
    stage_time_limits: Dict[int, float] = field(default_factory=dict)
    num_workers: int = 8
    random_seed: Optional[int] = None
    relative_gap_limit: Optional[float] = None
    log_search_progress: bool = False
    enable_lexicographic_optimization: bool = True
    max_stage: int = 4
    preserve_input_model: bool = True
    extra_sat_parameters: Dict[str, Any] = field(default_factory=dict)

    # Stage 4 weights (aligned with Module 3 Architecture v5 Section 3.5)
    preference_off_penalty_multiplier: int = 10
    preference_work_penalty_multiplier: int = 10
    preference_shift_penalty_multiplier: int = 10
    workload_deviation_weight: int = 2

    def validate(self) -> None:
        """Validate execution configuration before invoking CpSolver."""
        if self.max_time_in_seconds <= 0:
            raise ValueError(f"max_time_in_seconds must be > 0; got {self.max_time_in_seconds}.")
        if self.num_workers < 1:
            raise ValueError(f"num_workers must be >= 1; got {self.num_workers}.")
        if self.max_stage < 0 or self.max_stage > 4:
            raise ValueError(f"max_stage must be between 0 and 4; got {self.max_stage}.")
        for st_idx, limit in self.stage_time_limits.items():
            if st_idx not in _STAGE_NAMES:
                raise ValueError(f"Invalid stage index '{st_idx}' in stage_time_limits.")
            if limit <= 0:
                raise ValueError(f"stage_time_limits[{st_idx}] must be > 0; got {limit}.")
        if self.relative_gap_limit is not None and self.relative_gap_limit < 0:
            raise ValueError(f"relative_gap_limit must be >= 0; got {self.relative_gap_limit}.")
        if self.extra_sat_parameters:
            probe_params = cp_model.CpSolver().parameters
            for param_name in self.extra_sat_parameters:
                if not hasattr(probe_params, param_name):
                    raise ValueError(f"Unsupported OR-Tools SatParameters field '{param_name}'.")


@dataclass
class ExtractedDaySchedule:
    """Canonical daily schedule status extracted per (employee_id, work_date)."""

    employee_id: str
    work_date: date
    status: str  # WORK, WEEKLY_OFF, LEAVE, COMP_OFF, HOLIDAY, UNAVAILABLE, UNSCHEDULED
    shift_id: Optional[str] = None
    assigned_hours: float = 0.0
    assigned_minutes: int = 0
    shift_net_hours: float = 0.0
    shift_net_minutes: int = 0
    buffer_hours: float = 0.0
    buffer_minutes: int = 0
    absence_source_id: Optional[str] = None


@dataclass
class ExtractedProcessAssignment:
    """Active brand/process allocation extracted from y[e, d, b, p] == 1."""

    employee_id: str
    work_date: date
    brand_id: str
    process_id: str
    shift_id: str
    assignment_status: str = "WORK"
    assigned_hours: float = 0.0
    assigned_minutes: int = 0
    is_backup: bool = False
    assignment_role: Optional[str] = None


@dataclass
class ExtractedCoverageShortage:
    """Headcount shortage below minimum_staff extracted in DIAGNOSTIC mode."""

    brand_id: str
    process_id: str
    work_date: date
    required_min_staff: int
    assigned_staff: int
    shortage_headcount: int
    conflict_code: str = "COVERAGE_SHORTAGE_HEADCOUNT"
    severity: str = "ERROR"


@dataclass
class StageExecutionResult:
    """Execution telemetry and optimal/best bound recorded for one lexicographic stage."""

    stage_index: int
    stage_name: str
    status: str
    is_proven_optimal: bool = False
    objective_value: Optional[float] = None
    best_objective_bound: Optional[float] = None
    locked_bound: Optional[int] = None
    optimality_gap_note: Optional[str] = None
    runtime_seconds: float = 0.0
    wall_time_seconds: float = 0.0
    num_conflicts: int = 0
    num_branches: int = 0
    executed: bool = True


@dataclass
class SolverStatistics:
    """Aggregate solver telemetry and roster summary counts."""

    total_runtime_seconds: float = 0.0
    total_solver_wall_time_seconds: float = 0.0
    total_conflicts: int = 0
    total_branches: int = 0
    num_employees: int = 0
    num_dates: int = 0
    total_shifts_assigned: int = 0
    total_process_allocations: int = 0
    total_backup_allocations: int = 0
    total_temporary_allocations: int = 0
    total_shortage_headcount: int = 0
    shortage_events_count: int = 0
    employee_shift_counts: Dict[str, int] = field(default_factory=dict)
    status_counts: Dict[str, int] = field(default_factory=dict)
    stage_0_shortage_min: Optional[int] = None
    stage_1_shifts_min: Optional[int] = None
    stage_2_backups_min: Optional[int] = None
    stage_2_temporary_min: Optional[int] = None
    stage_3_allocations_min: Optional[int] = None
    stage_4_penalty_min: Optional[int] = None
    stages_required: int = 0
    stages_completed: int = 0
    stages_optimal: int = 0
    all_required_stages_optimal: bool = False
    non_optimal_stage_indices: List[int] = field(default_factory=list)


@dataclass
class RosterSolveResult:
    """Complete structured output from Step 5 solver execution (non-persisted)."""

    mode: str
    status: str  # OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN, MODEL_INVALID
    has_solution: bool
    solver_feasible: bool
    solver_optimal: bool
    is_publishable: bool  # Always False until Step 6 independent validation passes (and never True in DIAGNOSTIC)
    objective_value: Optional[float]
    runtime_seconds: float
    independent_validation_completed: bool = False
    publishability_reason: str = ""
    model_validation_message: str = ""
    day_schedules: List[ExtractedDaySchedule] = field(default_factory=list)
    assignments: List[ExtractedProcessAssignment] = field(default_factory=list)
    coverage_shortages: List[ExtractedCoverageShortage] = field(default_factory=list)
    stage_results: List[StageExecutionResult] = field(default_factory=list)
    weekly_off_ledgers: Dict[str, EmployeeWeeklyOffLedger] = field(default_factory=dict)
    replacement_off_requirements: List[ProposedReplacementOffRequirement] = field(default_factory=list)
    historical_capacity_warnings: List[ValidationIssue] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    statistics: SolverStatistics = field(default_factory=SolverStatistics)


# =============================================================================
# INTERNAL SOLVER HELPERS
# =============================================================================

def _create_configured_solver(
    exec_config: SolverExecutionConfig,
    time_limit_seconds: float,
) -> cp_model.CpSolver:
    """Instantiate and configure CpSolver parameters safely for a single stage."""
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1e-6, float(time_limit_seconds))
    solver.parameters.num_workers = exec_config.num_workers
    solver.parameters.log_search_progress = exec_config.log_search_progress
    if exec_config.random_seed is not None:
        solver.parameters.random_seed = exec_config.random_seed
    if exec_config.relative_gap_limit is not None:
        solver.parameters.relative_gap_limit = exec_config.relative_gap_limit

    for param_name, param_val in exec_config.extra_sat_parameters.items():
        if not hasattr(solver.parameters, param_name):
            raise ValueError(f"Unsupported OR-Tools SatParameters field '{param_name}'.")
        setattr(solver.parameters, param_name, param_val)
    return solver


def _compute_stage_time_limit(
    stage_idx: int,
    exec_config: SolverExecutionConfig,
    run_start: float,
) -> float:
    """Compute remaining time budget for the stage, honoring total and per-stage caps."""
    elapsed = time.perf_counter() - run_start
    remaining = max(0.0, exec_config.max_time_in_seconds - elapsed)
    if stage_idx in exec_config.stage_time_limits:
        return min(remaining, exec_config.stage_time_limits[stage_idx])
    return remaining


def _capture_solution_snapshot(
    built: BuiltRosterModel,
    solver: cp_model.CpSolver,
) -> Dict[int, int]:
    """Snapshot integer values for all decision variables by CpModel variable index."""
    snapshot: Dict[int, int] = {}
    for var_map in (
        built.x,
        built.is_off,
        built.is_holiday,
        built.is_unscheduled,
        built.s_assign,
        built.y,
        built.shortage_hc,
        built.brand_active,
    ):
        for var in var_map.values():
            snapshot[var.Index()] = int(solver.Value(var))
    return snapshot


def _apply_snapshot_hints(
    working_model: cp_model.CpModel,
    built: BuiltRosterModel,
    snapshot: Optional[Dict[int, int]],
) -> None:
    """Warm-start working_model with hints from the previous stage's solution snapshot."""
    if not snapshot:
        return
    working_model.ClearHints()
    for var_map in (
        built.x,
        built.is_off,
        built.is_holiday,
        built.is_unscheduled,
        built.s_assign,
        built.y,
        built.shortage_hc,
        built.brand_active,
    ):
        for var in var_map.values():
            idx = var.Index()
            if idx in snapshot:
                working_model.AddHint(var, snapshot[idx])


def _run_optimization_stage(
    stage_idx: int,
    working_model: cp_model.CpModel,
    objective_terms: List[Any],
    built: BuiltRosterModel,
    exec_config: SolverExecutionConfig,
    run_start: float,
    last_snapshot: Optional[Dict[int, int]],
    lock_upper_bound: bool = True,
    objective_expr: Optional[cp_model.LinearExpr] = None,
) -> Tuple[StageExecutionResult, Optional[Dict[int, int]]]:
    """Minimize one stage objective on working_model and optionally lock <= best_int."""
    stage_name = _STAGE_NAMES[stage_idx]
    budget = _compute_stage_time_limit(stage_idx, exec_config, run_start)
    if budget <= 0.0:
        return (
            StageExecutionResult(
                stage_index=stage_idx,
                stage_name=stage_name,
                status="UNKNOWN",
                is_proven_optimal=False,
                optimality_gap_note="No remaining time budget to execute stage.",
                executed=False,
            ),
            last_snapshot,
        )

    _apply_snapshot_hints(working_model, built, last_snapshot)
    expr = objective_expr if objective_expr is not None else (
        cp_model.LinearExpr.Sum(objective_terms) if objective_terms else 0
    )
    working_model.Minimize(expr)

    solver = _create_configured_solver(exec_config, budget)
    st_start = time.perf_counter()
    raw_status = solver.Solve(working_model)
    st_elapsed = time.perf_counter() - st_start
    status_str = _STATUS_NAMES.get(raw_status, "UNKNOWN")

    if status_str in _SOLUTION_STATUSES:
        obj_float = float(solver.ObjectiveValue())
        obj_int = int(round(obj_float))
        bound_val = float(solver.BestObjectiveBound())
        is_opt = status_str == "OPTIMAL"
        gap_note = (
            None
            if is_opt
            else (
                f"Stage {stage_idx} ({stage_name}) reached FEASIBLE (objective={obj_float}, "
                f"best_bound={bound_val}) before proving optimality."
            )
        )
        new_snapshot = _capture_solution_snapshot(built, solver)
        if lock_upper_bound:
            working_model.Add(expr <= obj_int)
        stage_res = StageExecutionResult(
            stage_index=stage_idx,
            stage_name=stage_name,
            status=status_str,
            is_proven_optimal=is_opt,
            objective_value=obj_float,
            best_objective_bound=bound_val,
            locked_bound=obj_int if lock_upper_bound else None,
            optimality_gap_note=gap_note,
            runtime_seconds=round(st_elapsed, 4),
            wall_time_seconds=round(float(solver.WallTime()), 4),
            num_conflicts=int(solver.NumConflicts()),
            num_branches=int(solver.NumBranches()),
            executed=True,
        )
        return stage_res, new_snapshot

    return (
        StageExecutionResult(
            stage_index=stage_idx,
            stage_name=stage_name,
            status=status_str,
            is_proven_optimal=False,
            optimality_gap_note=(
                f"Stage {stage_idx} ({stage_name}) ended with {status_str}; optimality not proven."
            ),
            runtime_seconds=round(st_elapsed, 4),
            wall_time_seconds=round(float(solver.WallTime()), 4),
            num_conflicts=int(solver.NumConflicts()),
            num_branches=int(solver.NumBranches()),
            executed=True,
        ),
        last_snapshot,
    )


def _build_stage4_objective(
    working_model: cp_model.CpModel,
    built: BuiltRosterModel,
    exec_config: SolverExecutionConfig,
    stage1_shifts_min: int,
) -> cp_model.LinearExpr:
    """Build Stage 4 linear integer objective for employee preferences and L1 workload fairness."""
    data = built.data
    date_set = set(data.dates)
    terms: List[Any] = []

    for pref in data.preferences:
        emp_id = pref.employee_id
        if emp_id not in data.employees:
            continue
        weight = max(0, int(pref.weight))
        if weight == 0:
            continue

        if pref.specific_date is not None:
            target_dates = [pref.specific_date] if pref.specific_date in date_set else []
        elif pref.weekday is not None:
            target_dates = [d for d in data.dates if d.weekday() == pref.weekday]
        else:
            target_dates = list(data.dates)

        for d in target_dates:
            if data.get_absence(emp_id, d) is not None or (emp_id, d) not in built.x:
                continue
            x_var = built.x[(emp_id, d)]
            if pref.preference_type == "PREFERRED_OFF":
                terms.append(exec_config.preference_off_penalty_multiplier * weight * x_var)
            elif pref.preference_type == "PREFERRED_WORK":
                terms.append(exec_config.preference_work_penalty_multiplier * weight * (1 - x_var))
            elif (
                pref.preference_type == "PREFERRED_SHIFT"
                and pref.preferred_shift_id in data.shifts
                and (emp_id, d, pref.preferred_shift_id) in built.s_assign
            ):
                s_var = built.s_assign[(emp_id, d, pref.preferred_shift_id)]
                terms.append(
                    exec_config.preference_shift_penalty_multiplier * weight * (x_var - s_var)
                )

    # Linear L1 workload deviation around T_target = round(Z1* / |E|)
    emp_ids = sorted(data.employees.keys())
    if emp_ids and exec_config.workload_deviation_weight > 0:
        max_days = len(data.dates)
        t_target = int(round(stage1_shifts_min / len(emp_ids)))
        for emp_id in emp_ids:
            dev_pos = working_model.NewIntVar(0, max_days, f"stage4_dev_pos_{emp_id}")
            dev_neg = working_model.NewIntVar(0, max_days, f"stage4_dev_neg_{emp_id}")
            working_model.Add(built.employee_shift_totals[emp_id] - t_target == dev_pos - dev_neg)
            terms.append(exec_config.workload_deviation_weight * (dev_pos + dev_neg))

    return cp_model.LinearExpr.Sum(terms) if terms else cp_model.LinearExpr.Sum([])


def _extract_solution_outputs(
    built: BuiltRosterModel,
    snapshot: Dict[int, int],
) -> Tuple[
    List[ExtractedDaySchedule],
    List[ExtractedProcessAssignment],
    List[ExtractedCoverageShortage],
    Dict[str, int],
    Dict[str, int],
    int,
]:
    """Decode solved decision variables into daily schedules, assignments, and shortages."""
    data = built.data
    emp_ids = sorted(data.employees.keys())
    shift_ids = sorted(data.shifts.keys())

    day_schedules: List[ExtractedDaySchedule] = []
    assignments: List[ExtractedProcessAssignment] = []
    coverage_shortages: List[ExtractedCoverageShortage] = []
    employee_shift_counts: Dict[str, int] = {emp_id: 0 for emp_id in emp_ids}
    status_counts: Dict[str, int] = {
        "WORK": 0,
        "WEEKLY_OFF": 0,
        "LEAVE": 0,
        "COMP_OFF": 0,
        "HOLIDAY": 0,
        "UNAVAILABLE": 0,
        "UNSCHEDULED": 0,
    }
    backup_allocations = 0
    temporary_allocations = 0

    for emp_id in emp_ids:
        for d in data.dates:
            absence = data.get_absence(emp_id, d)
            if absence is not None:
                status_counts[absence.absence_type] += 1
                day_schedules.append(
                    ExtractedDaySchedule(
                        employee_id=emp_id,
                        work_date=d,
                        status=absence.absence_type,
                        absence_source_id=absence.source_id,
                    )
                )
                continue

            if snapshot.get(built.x[(emp_id, d)].Index(), 0) == 1:
                active_shift_id: Optional[str] = None
                for s_id in shift_ids:
                    if snapshot.get(built.s_assign[(emp_id, d, s_id)].Index(), 0) == 1:
                        active_shift_id = s_id
                        break

                shift_net_mins = data.shifts[active_shift_id].net_work_minutes if active_shift_id else 0
                assigned_mins = 0
                for brand_id, process_id in sorted(data.daily_eligibility.get((emp_id, d), set())):
                    y_var = built.y.get((emp_id, d, brand_id, process_id))
                    if y_var is not None and snapshot.get(y_var.Index(), 0) == 1:
                        req_hours = data.daily_coverage[(brand_id, process_id, d)][2]
                        proc_mins = int(round(req_hours * 60))
                        assigned_mins += proc_mins
                        role_type = data.get_assignment_type(emp_id, d, brand_id, process_id)
                        is_backup = (role_type == "BACKUP")
                        if is_backup:
                            backup_allocations += 1
                        elif role_type == "TEMPORARY":
                            temporary_allocations += 1
                        assignments.append(
                            ExtractedProcessAssignment(
                                employee_id=emp_id,
                                work_date=d,
                                brand_id=brand_id,
                                process_id=process_id,
                                shift_id=active_shift_id or "",
                                assignment_status="WORK",
                                assigned_hours=round(req_hours, 2),
                                assigned_minutes=proc_mins,
                                is_backup=is_backup,
                                assignment_role=role_type,
                            )
                        )

                buffer_mins = max(0, shift_net_mins - assigned_mins)
                employee_shift_counts[emp_id] += 1
                status_counts["WORK"] += 1
                day_schedules.append(
                    ExtractedDaySchedule(
                        employee_id=emp_id,
                        work_date=d,
                        status="WORK",
                        shift_id=active_shift_id,
                        assigned_hours=round(assigned_mins / 60.0, 2),
                        assigned_minutes=assigned_mins,
                        shift_net_hours=round(shift_net_mins / 60.0, 2),
                        shift_net_minutes=shift_net_mins,
                        buffer_hours=round(buffer_mins / 60.0, 2),
                        buffer_minutes=buffer_mins,
                    )
                )
            elif snapshot.get(built.is_off[(emp_id, d)].Index(), 0) == 1:
                status_counts["WEEKLY_OFF"] += 1
                day_schedules.append(
                    ExtractedDaySchedule(employee_id=emp_id, work_date=d, status="WEEKLY_OFF")
                )
            elif snapshot.get(built.is_holiday[(emp_id, d)].Index(), 0) == 1:
                status_counts["HOLIDAY"] += 1
                day_schedules.append(
                    ExtractedDaySchedule(employee_id=emp_id, work_date=d, status="HOLIDAY")
                )
            else:
                status_counts["UNSCHEDULED"] += 1
                day_schedules.append(
                    ExtractedDaySchedule(employee_id=emp_id, work_date=d, status="UNSCHEDULED")
                )

    if built.config.mode == "DIAGNOSTIC":
        for d in data.dates:
            for brand_id, process_id in sorted(data.operating_processes.get(d, set())):
                sh_var = built.shortage_hc.get((brand_id, process_id, d))
                if sh_var is None:
                    continue
                sh_val = snapshot.get(sh_var.Index(), 0)
                if sh_val > 0:
                    min_staff = data.daily_coverage[(brand_id, process_id, d)][0]
                    assigned_staff = sum(
                        snapshot.get(built.y[(emp_id, d, brand_id, process_id)].Index(), 0)
                        for emp_id in emp_ids
                        if (emp_id, d, brand_id, process_id) in built.y
                    )
                    coverage_shortages.append(
                        ExtractedCoverageShortage(
                            brand_id=brand_id,
                            process_id=process_id,
                            work_date=d,
                            required_min_staff=min_staff,
                            assigned_staff=assigned_staff,
                            shortage_headcount=sh_val,
                        )
                    )

    return (
        day_schedules,
        assignments,
        coverage_shortages,
        employee_shift_counts,
        status_counts,
        backup_allocations,
        temporary_allocations,
    )


def _finalize_statistics(
    built: BuiltRosterModel,
    stage_sequence: List[int],
    stage_results: List[StageExecutionResult],
    total_runtime: float,
    assignments: List[ExtractedProcessAssignment],
    coverage_shortages: List[ExtractedCoverageShortage],
    employee_shift_counts: Dict[str, int],
    status_counts: Dict[str, int],
    backup_allocations: int,
    temporary_allocations: int = 0,
    stage_2_temporary_min: Optional[int] = None,
) -> SolverStatistics:
    """Aggregate stage telemetry and extracted roster summary counts."""
    stage_mins: Dict[int, Optional[int]] = {i: None for i in range(5)}
    total_wall = 0.0
    total_conflicts = 0
    total_branches = 0
    completed = 0
    optimal_stages = 0
    status_by_idx: Dict[int, str] = {}

    for st in stage_results:
        total_wall += st.wall_time_seconds
        total_conflicts += st.num_conflicts
        total_branches += st.num_branches
        status_by_idx[st.stage_index] = st.status
        if st.status in _SOLUTION_STATUSES:
            completed += 1
            if st.objective_value is not None:
                stage_mins[st.stage_index] = int(round(st.objective_value))
        if st.status == "OPTIMAL":
            optimal_stages += 1

    non_optimal = [idx for idx in stage_sequence if status_by_idx.get(idx) != "OPTIMAL"]
    all_optimal = bool(stage_sequence) and len(non_optimal) == 0

    return SolverStatistics(
        total_runtime_seconds=round(total_runtime, 4),
        total_solver_wall_time_seconds=round(total_wall, 4),
        total_conflicts=total_conflicts,
        total_branches=total_branches,
        num_employees=len(built.data.employees),
        num_dates=len(built.data.dates),
        total_shifts_assigned=sum(employee_shift_counts.values()),
        total_process_allocations=len(assignments),
        total_backup_allocations=backup_allocations,
        total_temporary_allocations=temporary_allocations,
        total_shortage_headcount=sum(s.shortage_headcount for s in coverage_shortages),
        shortage_events_count=len(coverage_shortages),
        employee_shift_counts=employee_shift_counts,
        status_counts=status_counts,
        stage_0_shortage_min=stage_mins[0],
        stage_1_shifts_min=stage_mins[1],
        stage_2_backups_min=stage_mins[2],
        stage_2_temporary_min=stage_2_temporary_min,
        stage_3_allocations_min=stage_mins[3],
        stage_4_penalty_min=stage_mins[4],
        stages_required=len(stage_sequence),
        stages_completed=completed,
        stages_optimal=optimal_stages,
        all_required_stages_optimal=all_optimal,
        non_optimal_stage_indices=non_optimal,
    )


# =============================================================================
# PUBLIC SOLVER EXECUTION ENTRY POINT
# =============================================================================

def solve_roster_model(
    built: BuiltRosterModel,
    execution_config: Optional[SolverExecutionConfig] = None,
) -> RosterSolveResult:
    """Execute OR-Tools CP-SAT over BuiltRosterModel in STRICT or DIAGNOSTIC mode.

    Does NOT write anything to the database, validate post-solve DB persistence,
    or mark the result ready for publishing (Step 6 handles independent validation).
    """
    exec_config = execution_config or SolverExecutionConfig()
    exec_config.validate()

    run_start = time.perf_counter()
    mode = built.config.mode
    warnings: List[str] = []
    if mode == "DIAGNOSTIC":
        warnings.append(
            "Solved in DIAGNOSTIC mode. Diagnostic rosters are non-publishable and intended "
            "for shortage/conflict analysis only."
        )

    # Validate CpModel upfront to catch MODEL_INVALID cleanly
    validation_msg = built.model.Validate()
    if validation_msg:
        total_runtime = time.perf_counter() - run_start
        return RosterSolveResult(
            mode=mode,
            status="MODEL_INVALID",
            has_solution=False,
            solver_feasible=False,
            solver_optimal=False,
            is_publishable=False,
            independent_validation_completed=False,
            publishability_reason=f"CP-SAT model invalid: {validation_msg}",
            objective_value=None,
            runtime_seconds=round(total_runtime, 4),
            model_validation_message=validation_msg,
            weekly_off_ledgers=built.weekly_off_ledgers,
            replacement_off_requirements=built.replacement_off_requirements,
            historical_capacity_warnings=built.historical_capacity_warnings,
            warnings=warnings + [f"CP-SAT model validation failed: {validation_msg}"],
            statistics=_finalize_statistics(built, [], [], total_runtime, [], [], {}, {}, 0),
        )

    working_model = built.model.Clone() if exec_config.preserve_input_model else built.model
    stage_results: List[StageExecutionResult] = []
    snapshot: Optional[Dict[int, int]] = None
    last_executed_status: str = "UNKNOWN"

    # Stage plan: Stage 0 only in DIAGNOSTIC mode; Stages 1..max_stage when lexicographic
    target_max_stage = exec_config.max_stage
    if not exec_config.enable_lexicographic_optimization:
        target_max_stage = 0 if mode == "DIAGNOSTIC" else min(1, exec_config.max_stage)

    stage_sequence: List[int] = []
    if mode == "DIAGNOSTIC":
        stage_sequence.append(0)
    for st_idx in range(1, target_max_stage + 1):
        stage_sequence.append(st_idx)

    stage1_shifts_val = 0
    stage2_temporary_min: Optional[int] = None

    for st_idx in stage_sequence:
        if st_idx == 0:
            st_res, snapshot = _run_optimization_stage(
                stage_idx=0,
                working_model=working_model,
                objective_terms=built.stage0_shortage_terms,
                built=built,
                exec_config=exec_config,
                run_start=run_start,
                last_snapshot=snapshot,
                lock_upper_bound=bool(built.stage0_shortage_terms),
            )
        elif st_idx == 1:
            st_res, snapshot = _run_optimization_stage(
                stage_idx=1,
                working_model=working_model,
                objective_terms=built.stage1_shift_terms,
                built=built,
                exec_config=exec_config,
                run_start=run_start,
                last_snapshot=snapshot,
                lock_upper_bound=True,
            )
            if st_res.status in _SOLUTION_STATUSES and st_res.objective_value is not None:
                stage1_shifts_val = int(round(st_res.objective_value))
        elif st_idx == 2:
            if not built.stage2_backup_terms and not built.stage2_temporary_terms:
                st_res = StageExecutionResult(
                    stage_index=2,
                    stage_name=_STAGE_NAMES[2],
                    status="OPTIMAL",
                    is_proven_optimal=True,
                    objective_value=0.0,
                    best_objective_bound=0.0,
                    locked_bound=0,
                    executed=False,
                )
            elif not built.stage2_temporary_terms:
                # Identical single-pass Stage 2 behavior when no TEMPORARY assignments exist
                st_res, snapshot = _run_optimization_stage(
                    stage_idx=2,
                    working_model=working_model,
                    objective_terms=built.stage2_backup_terms,
                    built=built,
                    exec_config=exec_config,
                    run_start=run_start,
                    last_snapshot=snapshot,
                    lock_upper_bound=True,
                )
            else:
                # Exact lexicographic priority: PRIMARY > TEMPORARY > BACKUP
                # Sub-pass 2a: strictly minimize BACKUP allocations first and lock Z2*
                if not built.stage2_backup_terms:
                    bkp_res = StageExecutionResult(
                        stage_index=2,
                        stage_name=_STAGE_NAMES[2],
                        status="OPTIMAL",
                        is_proven_optimal=True,
                        objective_value=0.0,
                        best_objective_bound=0.0,
                        locked_bound=0,
                        executed=False,
                    )
                else:
                    bkp_res, snapshot = _run_optimization_stage(
                        stage_idx=2,
                        working_model=working_model,
                        objective_terms=built.stage2_backup_terms,
                        built=built,
                        exec_config=exec_config,
                        run_start=run_start,
                        last_snapshot=snapshot,
                        lock_upper_bound=True,
                    )

                if bkp_res.status not in _SOLUTION_STATUSES:
                    st_res = bkp_res
                else:
                    # Sub-pass 2b: subject to locked BACKUP <= Z2*, minimize TEMPORARY allocations
                    temp_res, snapshot = _run_optimization_stage(
                        stage_idx=2,
                        working_model=working_model,
                        objective_terms=built.stage2_temporary_terms,
                        built=built,
                        exec_config=exec_config,
                        run_start=run_start,
                        last_snapshot=snapshot,
                        lock_upper_bound=True,
                    )
                    if temp_res.status in _SOLUTION_STATUSES and temp_res.objective_value is not None:
                        stage2_temporary_min = int(round(temp_res.objective_value))

                    both_optimal = (bkp_res.status == "OPTIMAL" and temp_res.status == "OPTIMAL")
                    if temp_res.status in _SOLUTION_STATUSES:
                        merged_status = "OPTIMAL" if both_optimal else "FEASIBLE"
                    elif snapshot is not None and temp_res.status == "UNKNOWN":
                        merged_status = "UNKNOWN"
                    else:
                        merged_status = temp_res.status

                    gap_parts = [p for p in (bkp_res.optimality_gap_note, temp_res.optimality_gap_note) if p]
                    st_res = StageExecutionResult(
                        stage_index=2,
                        stage_name=_STAGE_NAMES[2],
                        status=merged_status,
                        is_proven_optimal=both_optimal,
                        objective_value=bkp_res.objective_value,
                        best_objective_bound=bkp_res.best_objective_bound,
                        locked_bound=bkp_res.locked_bound,
                        optimality_gap_note="; ".join(gap_parts) if gap_parts else None,
                        runtime_seconds=round(bkp_res.runtime_seconds + temp_res.runtime_seconds, 4),
                        wall_time_seconds=round(bkp_res.wall_time_seconds + temp_res.wall_time_seconds, 4),
                        num_conflicts=bkp_res.num_conflicts + temp_res.num_conflicts,
                        num_branches=bkp_res.num_branches + temp_res.num_branches,
                        executed=bool(bkp_res.executed or temp_res.executed),
                    )
        elif st_idx == 3:
            st_res, snapshot = _run_optimization_stage(
                stage_idx=3,
                working_model=working_model,
                objective_terms=built.stage3_allocation_terms,
                built=built,
                exec_config=exec_config,
                run_start=run_start,
                last_snapshot=snapshot,
                lock_upper_bound=True,
            )
        else:
            stage4_expr = _build_stage4_objective(
                working_model=working_model,
                built=built,
                exec_config=exec_config,
                stage1_shifts_min=stage1_shifts_val,
            )
            st_res, snapshot = _run_optimization_stage(
                stage_idx=4,
                working_model=working_model,
                objective_terms=[],
                built=built,
                exec_config=exec_config,
                run_start=run_start,
                last_snapshot=snapshot,
                lock_upper_bound=False,
                objective_expr=stage4_expr,
            )

        stage_results.append(st_res)
        last_executed_status = st_res.status

        if st_res.status == "FEASIBLE":
            warnings.append(
                f"Stage {st_idx} ({st_res.stage_name}) returned FEASIBLE without proven optimality; "
                "global lexicographic optimality cannot be claimed."
            )
        elif st_res.status not in _SOLUTION_STATUSES:
            if snapshot is not None and st_res.status == "UNKNOWN":
                warnings.append(
                    f"Stage {st_idx} ({st_res.stage_name}) terminated with UNKNOWN status; "
                    "retaining best valid FEASIBLE solution from prior completed stage without claiming global optimality."
                )
            break

    total_runtime = time.perf_counter() - run_start

    if snapshot is None:
        reason = (
            "DIAGNOSTIC mode rosters are never publishable."
            if mode == "DIAGNOSTIC"
            else f"No feasible STRICT solution found (solver status: {last_executed_status})."
        )
        return RosterSolveResult(
            mode=mode,
            status=last_executed_status,
            has_solution=False,
            solver_feasible=False,
            solver_optimal=False,
            is_publishable=False,
            independent_validation_completed=False,
            publishability_reason=reason,
            objective_value=None,
            runtime_seconds=round(total_runtime, 4),
            weekly_off_ledgers=built.weekly_off_ledgers,
            replacement_off_requirements=built.replacement_off_requirements,
            historical_capacity_warnings=built.historical_capacity_warnings,
            stage_results=stage_results,
            warnings=warnings,
            statistics=_finalize_statistics(
                built, stage_sequence, stage_results, total_runtime, [], [], {}, {}, 0
            ),
        )

    (
        day_schedules,
        assignments,
        coverage_shortages,
        employee_shift_counts,
        status_counts,
        backup_allocations,
        temporary_allocations,
    ) = _extract_solution_outputs(built, snapshot)

    stats = _finalize_statistics(
        built,
        stage_sequence,
        stage_results,
        total_runtime,
        assignments,
        coverage_shortages,
        employee_shift_counts,
        status_counts,
        backup_allocations,
        temporary_allocations=temporary_allocations,
        stage_2_temporary_min=stage2_temporary_min,
    )

    # Global lexicographic optimality holds iff EVERY required stage is proven OPTIMAL
    is_globally_optimal = stats.all_required_stages_optimal
    final_status = "OPTIMAL" if is_globally_optimal else "FEASIBLE"

    # Publishability strictly requires independent Step 6 validation (and is never permitted in DIAGNOSTIC)
    is_publishable = False
    publishability_reason = (
        "DIAGNOSTIC mode rosters are never publishable."
        if mode == "DIAGNOSTIC"
        else "Pending Step 6 independent roster validation before publishing eligibility can be confirmed."
    )

    last_sol_obj: Optional[float] = None
    for st in reversed(stage_results):
        if st.status in _SOLUTION_STATUSES and st.objective_value is not None:
            last_sol_obj = st.objective_value
            break

    return RosterSolveResult(
        mode=mode,
        status=final_status,
        has_solution=True,
        solver_feasible=True,
        solver_optimal=is_globally_optimal,
        is_publishable=is_publishable,
        independent_validation_completed=False,
        publishability_reason=publishability_reason,
        objective_value=last_sol_obj,
        runtime_seconds=round(total_runtime, 4),
        day_schedules=day_schedules,
        assignments=assignments,
        coverage_shortages=coverage_shortages,
        stage_results=stage_results,
        weekly_off_ledgers=built.weekly_off_ledgers,
        replacement_off_requirements=built.replacement_off_requirements,
        historical_capacity_warnings=built.historical_capacity_warnings,
        warnings=warnings,
        statistics=stats,
    )

