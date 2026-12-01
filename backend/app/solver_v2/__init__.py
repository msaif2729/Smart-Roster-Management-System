"""Simplified V2 OR-Tools CP-SAT Roster Solver Package.

Isolated from V1 (``app.solver``) so V1 remains completely intact as a rollback
path. Currently implements Step 1 (Data Loading & Pre-Validation), Step 2
(Single-Model CP-SAT Solver & Deterministic Diagnostics), and Step 3
(Independent V2 Validator).
"""

from app.solver_v2.cp_solver import (
    BuiltV2Model,
    ExtractedCoverageShortage,
    ExtractedDaySchedule,
    ExtractedProcessAssignment,
    ProposedReplacementOffRequirement,
    V2PreferenceOutcome,
    V2PreSolverValidationError,
    V2SolveResult,
    V2SolverConfig,
    build_v2_cp_model,
    solve_v2_roster,
)
from app.solver_v2.data_loader import (
    AbsenceRecord,
    AssignmentData,
    BrandData,
    CapacityData,
    CoverageRequirementData,
    DataLoaderWarning,
    EmployeeData,
    HistoricalShiftData,
    PodData,
    ProcessData,
    PublicHolidayData,
    SchedulingDefaultsData,
    ShiftData,
    V2SchedulingInputData,
    WeeklyOffPolicyData,
    WeeklyOffPreferenceData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    calculate_shift_durations,
    load_v2_scheduling_data,
)
from app.solver_v2.diagnostics import (
    DeterministicConflict,
    analyze_infeasibility_deterministically,
)
from app.solver_v2.pre_validator import (
    PreSolverValidationResult,
    ValidationIssue,
    validate_v2_scheduling_data,
)
from app.solver_v2.validator import (
    V2ValidationResult,
    validate_v2_roster_solution,
)

__all__ = [
    "AbsenceRecord",
    "AssignmentData",
    "BrandData",
    "BuiltV2Model",
    "CapacityData",
    "CoverageRequirementData",
    "DataLoaderWarning",
    "DeterministicConflict",
    "EmployeeData",
    "ExtractedCoverageShortage",
    "ExtractedDaySchedule",
    "ExtractedProcessAssignment",
    "HistoricalShiftData",
    "PodData",
    "PreSolverValidationResult",
    "ProcessData",
    "ProposedReplacementOffRequirement",
    "PublicHolidayData",
    "SchedulingDefaultsData",
    "ShiftData",
    "V2PreSolverValidationError",
    "V2PreferenceOutcome",
    "V2SchedulingInputData",
    "V2SolveResult",
    "V2SolverConfig",
    "V2ValidationResult",
    "ValidationIssue",
    "WeeklyOffPolicyData",
    "WeeklyOffPreferenceData",
    "WorkingRuleData",
    "analyze_infeasibility_deterministically",
    "build_v2_cp_model",
    "calculate_rest_hours_between_shifts",
    "calculate_shift_durations",
    "load_v2_scheduling_data",
    "solve_v2_roster",
    "validate_v2_roster_solution",
    "validate_v2_scheduling_data",
]
