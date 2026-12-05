"""Pydantic v2 request and response schemas for Module 3 Roster Generation API (Step 8)."""

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


# =============================================================================
# REQUEST SCHEMAS
# =============================================================================

class PendingReplacementObligationInput(BaseModel):
    """Optional unresolved prior-month holiday replacement-off obligation."""

    employee_id: str = Field(..., min_length=1, max_length=20)
    holiday_date: date
    holiday_id: Optional[str] = Field(default=None, max_length=20)
    holiday_name: Optional[str] = Field(default=None, max_length=120)
    status: Literal["PENDING_MANAGER_SELECTION"] = "PENDING_MANAGER_SELECTION"
    auto_approved_comp_off: bool = False
    reason: str = "PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF"


class PriorMonthEmployeeContextInput(BaseModel):
    """Optional verified published prior-month boundary data for an employee."""

    employee_id: str = Field(..., min_length=1, max_length=20)
    carry_forward_sevenths: int = 0
    boundary_week_prior_days: int = Field(default=0, ge=0, le=6)
    boundary_week_prior_accrual_sevenths: int = Field(default=0, ge=0)
    boundary_week_actual_offs: int = Field(default=0, ge=0, le=6)
    boundary_week_actual_work_minutes: int = Field(default=0, ge=0)
    boundary_week_prior_weekly_cap_minutes: Optional[int] = Field(default=None, ge=0)
    has_published_history: bool = False
    carried_pending_replacement_offs: List[PendingReplacementObligationInput] = Field(default_factory=list)


class RosterGenerationRequest(BaseModel):
    """Input payload for POST /api/v1/rosters/generate."""

    solver_engine: Literal["v1", "v2"] = Field(
        default="v1",
        description="Roster solver engine to run ('v1' default, or 'v2' simplified CP-SAT).",
    )
    year: int = Field(..., ge=2000, le=2100, description="Target scheduling year (e.g., 2026).")
    month: int = Field(..., ge=1, le=12, description="Target scheduling month (1-12).")
    mode: Literal["STRICT", "DIAGNOSTIC"] = Field(
        default="STRICT",
        description="STRICT enforces all hard coverage constraints; DIAGNOSTIC quantifies minimum shortages.",
    )
    region_code: str = Field(default="IN-MH", min_length=2, max_length=20)
    roster_name: Optional[str] = Field(default=None, min_length=1, max_length=150)

    # Agreed ModelConfig options (finalized business defaults)
    allow_multi_brand_per_shift: bool = True
    max_brands_per_employee_per_day: Optional[int] = Field(default=None, ge=1)
    weekly_off_quota_mode: Literal["MINIMUM", "EXACT"] = "MINIMUM"
    capacity_counts_full_shift_hours: bool = True
    trailing_partial_week_policy: Literal["PROPORTIONAL", "UNCONSTRAINED"] = "PROPORTIONAL"
    holiday_on_fixed_off_policy: Literal["COMPENSATORY_ROLLOVER", "HOLIDAY_PRECEDENCE"] = "COMPENSATORY_ROLLOVER"

    # Solver execution parameters
    max_time_in_seconds: float = Field(default=60.0, gt=0.0, le=600.0)
    stage_time_limits: Dict[int, float] = Field(default_factory=dict)
    num_workers: int = Field(default=8, ge=1, le=32)
    random_seed: Optional[int] = None
    relative_gap_limit: Optional[float] = Field(default=None, ge=0.0)
    enable_lexicographic_optimization: bool = True
    max_stage: int = Field(default=4, ge=0, le=4)

    # Optional cross-month boundary context
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContextInput]] = None

    @field_validator("stage_time_limits")
    @classmethod
    def validate_stage_time_limits(cls, value: Dict[int, float]) -> Dict[int, float]:
        for stage_idx, limit in value.items():
            if stage_idx < 0 or stage_idx > 4:
                raise ValueError(f"Invalid stage index {stage_idx}; must be between 0 and 4.")
            if limit <= 0:
                raise ValueError(f"Stage time limit for stage {stage_idx} must be > 0; got {limit}.")
        return value


# =============================================================================
# RESPONSE SCHEMAS (JSON-SERIALIZABLE VIEWS OVER STEPS 3-7)
# =============================================================================

class ValidationIssueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    severity: str
    category: str
    message: str
    is_blocking: bool
    employee_id: Optional[str] = None
    conflict_date: Optional[date] = None
    brand_id: Optional[str] = None
    process_id: Optional[str] = None
    shift_id: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


class StageExecutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stage_index: int
    stage_name: str
    status: str
    is_proven_optimal: bool
    objective_value: Optional[float] = None
    best_objective_bound: Optional[float] = None
    locked_bound: Optional[int] = None
    optimality_gap_note: Optional[str] = None
    runtime_seconds: float
    wall_time_seconds: float
    num_conflicts: int
    num_branches: int
    executed: bool


class SolverStatisticsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_runtime_seconds: float
    total_solver_wall_time_seconds: float
    total_conflicts: int
    total_branches: int
    num_employees: int
    num_dates: int
    total_shifts_assigned: int
    total_process_allocations: int
    total_backup_allocations: int
    total_temporary_allocations: int = 0
    total_shortage_headcount: int
    shortage_events_count: int
    employee_shift_counts: Dict[str, int]
    status_counts: Dict[str, int]
    stage_0_shortage_min: Optional[int] = None
    stage_1_shifts_min: Optional[int] = None
    stage_2_backups_min: Optional[int] = None
    stage_2_temporary_min: Optional[int] = None
    stage_3_allocations_min: Optional[int] = None
    stage_4_penalty_min: Optional[int] = None
    stages_required: int
    stages_completed: int
    stages_optimal: int
    all_required_stages_optimal: bool
    non_optimal_stage_indices: List[int]


class MappedDayScheduleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    employee_id: str
    employee_code: str
    full_name: str
    pod_id: Optional[str] = None
    work_date: date
    status: str
    shift_id: Optional[str] = None
    shift_code: Optional[str] = None
    shift_name: Optional[str] = None
    assigned_hours: float
    assigned_minutes: int
    shift_net_hours: float
    shift_net_minutes: int
    buffer_hours: float
    buffer_minutes: int
    absence_source_id: Optional[str] = None
    has_conflict: bool


class MappedRosterAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    employee_id: str
    employee_code: str
    full_name: str
    pod_id: Optional[str] = None
    work_date: date
    brand_id: str
    brand_code: str
    brand_name: str
    process_id: str
    process_code: str
    process_name: str
    shift_id: str
    shift_code: Optional[str] = None
    shift_name: Optional[str] = None
    assignment_status: str
    assigned_hours: float
    assigned_minutes: int
    is_backup: bool
    role_label: str
    is_manual_override: bool


class MappedCoverageResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    brand_id: str
    brand_code: str
    brand_name: str
    process_id: str
    process_code: str
    process_name: str
    work_date: date
    is_operating: bool
    minimum_staff: int
    maximum_staff: Optional[int] = None
    assigned_staff: int
    assigned_employee_ids: List[str]
    required_hours_per_employee: float
    shortage_headcount: int
    overstaffed_headcount: int
    coverage_status: str


class EmployeeWorkloadSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    employee_id: str
    employee_code: str
    full_name: str
    pod_id: Optional[str] = None
    work_days: int
    weekly_off_days: int
    holiday_days: int
    leave_days: int
    comp_off_days: int
    unavailable_days: int
    unscheduled_days: int
    total_shift_net_hours: float
    total_allocated_workload_hours: float
    total_buffer_hours: float
    total_process_allocations: int
    backup_allocation_count: int
    shift_counts: Dict[str, int]
    preferences_evaluated: int
    preferences_satisfied: int
    preferences_unmet: int


class WeeklyOffWeekBreakdownResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    iso_year: int
    iso_week: int
    dates_in_month: List[date]
    accrued_sevenths: int
    prior_boundary_offs_credited: int
    required_offs_in_month: int
    available_non_absent_days: int
    fixed_off_days_count: int
    fixed_absorbed_count: int
    pending_replacement_offs_count: int


class EmployeeWeeklyOffLedgerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    employee_id: str
    prior_carry_forward_sevenths: int
    boundary_week_prior_accrual_sevenths: int
    current_period_accrual_sevenths: int
    total_accrued_sevenths: int
    gross_monthly_target_offs: int
    actual_offs_already_taken: int
    fixed_absorbed_adjustment: int
    remaining_required_offs: int
    ending_fractional_balance_sevenths: int
    pending_replacement_offs_count: int
    pending_replacement_sevenths: int
    post_replacement_fractional_balance_sevenths: int
    carried_pending_replacement_offs_count: int
    current_period_pending_replacement_offs_count: int
    weekly_breakdown: List[WeeklyOffWeekBreakdownResponse]


class MappedReplacementOffResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    employee_id: str
    employee_code: str
    full_name: str
    holiday_date: date
    holiday_id: Optional[str] = None
    holiday_name: Optional[str] = None
    status: str
    auto_approved_comp_off: bool
    is_carried_over: bool
    eligible_candidate_dates: List[date]
    requires_carry_forward_review: bool
    reason: str
    validation_checks_required: List[str]
    obligation_id: Optional[int] = None
    origin_roster_run_id: Optional[int] = None
    roster_run_id: Optional[int] = None
    original_fixed_weekly_off_date: Optional[date] = None
    selected_replacement_date: Optional[date] = None
    resolved_by_user_id: Optional[int] = None
    resolved_by_employee_id: Optional[str] = None
    resolver_snapshot: Optional[str] = None
    resolved_at: Optional[datetime] = None
    resolution_notes: Optional[str] = None
    validation_warnings: List[str] = Field(default_factory=list)


class MappedConflictResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    conflict_code: str
    conflict_category: str
    severity: str
    message: str
    resolution_status: str
    employee_id: Optional[str] = None
    conflict_date: Optional[date] = None
    brand_id: Optional[str] = None
    process_id: Optional[str] = None
    shift_id: Optional[str] = None
    required_value: Optional[float] = None
    actual_value: Optional[float] = None
    source_stages: List[str]
    details: Optional[Dict[str, Any]] = None


class MappedResultSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    num_employees: int
    num_dates: int
    total_day_schedules: int
    status_counts: Dict[str, int]
    total_assignments: int
    primary_assignments: int
    backup_assignments: int
    temporary_assignments: int = 0
    operating_coverage_slots: int
    coverage_met_slots: int
    coverage_understaffed_slots: int
    coverage_overstaffed_slots: int
    total_shortage_headcount: int
    total_conflicts: int
    hard_error_count: int
    diagnostic_shortage_count: int
    warning_count: int
    preference_conflict_count: int
    pending_replacement_offs_count: int
    preferences_evaluated: int
    preferences_satisfied: int
    preferences_unmet: int


class RosterPreferenceOutcomeResponse(BaseModel):
    """Evaluated preference satisfaction detail (including unmet reason when available)."""

    model_config = ConfigDict(from_attributes=True)

    preference_id: str
    employee_id: str
    preference_type: str = "PREFERRED_OFF"
    target_date: Optional[date] = None
    weekday: Optional[int] = None
    preferred_shift_id: Optional[str] = None
    weight: int = 1
    satisfied: bool = True
    actual_status: Optional[str] = None
    actual_shift_id: Optional[str] = None
    message: str = ""
    unsatisfied_reason: Optional[str] = None


class HistoricalContextStatusResponse(BaseModel):
    """Visibility into whether previous-month boundary history was available and verified."""

    model_config = ConfigDict(from_attributes=True)

    historical_status: str = "COMPLETE"  # COMPLETE, COLD_START_MISSING, PARTIAL_MISSING
    has_published_prior_month: bool = False
    prior_month: Optional[date] = None
    published_prior_run_id: Optional[int] = None
    employees_with_history_count: int = 0
    employees_missing_history_count: int = 0
    boundary_checks_fully_verified: bool = False
    unverified_checks: List[str] = Field(default_factory=list)
    requires_cold_start_acknowledgement: bool = False
    cold_start_acknowledged: bool = False
    acknowledged_by: Optional[str] = None
    acknowledged_by_role: Optional[str] = None
    acknowledged_at: Optional[datetime] = None
    acknowledgement_reason: Optional[str] = None
    summary: str = ""


class RosterGenerationResponse(BaseModel):
    """Complete JSON response returned by POST /api/v1/rosters/generate (persisted run)."""

    model_config = ConfigDict(from_attributes=True)

    roster_run_id: int
    roster_name: str
    solver_engine: str = "v1"
    persisted: bool = True
    created_at: datetime
    published_at: Optional[datetime] = None

    year: int
    month: int
    start_date: date
    end_date: date
    mode: str
    region_code: str

    # Lifecycle & Publishability Summary
    recommended_run_status: str
    is_valid: bool
    is_publishable: bool
    publishability_reason: str

    # Pre-Solver Validation Summary
    pre_solver_valid: bool
    pre_solver_blocking_errors: List[ValidationIssueResponse] = Field(default_factory=list)
    pre_solver_warnings: List[ValidationIssueResponse] = Field(default_factory=list)

    # Step 5 Solver Status & Telemetry
    solver_status: str
    has_solution: bool
    solver_feasible: bool
    solver_optimal: bool
    objective_value: Optional[float] = None
    runtime_seconds: float
    stage_results: List[StageExecutionResponse] = Field(default_factory=list)
    solver_statistics: SolverStatisticsResponse

    # Step 6 Independent Validation Status
    validation_status: str
    independent_validation_completed: bool
    validation_error_count: int
    validation_warning_count: int
    validation_info_count: int

    # Step 7 Mapped Roster Outputs
    day_schedules: List[MappedDayScheduleResponse] = Field(default_factory=list)
    assignments: List[MappedRosterAssignmentResponse] = Field(default_factory=list)
    coverage_results: List[MappedCoverageResultResponse] = Field(default_factory=list)
    employee_workloads: Dict[str, EmployeeWorkloadSummaryResponse] = Field(default_factory=dict)
    weekly_off_ledgers: Dict[str, EmployeeWeeklyOffLedgerResponse] = Field(default_factory=dict)
    replacement_off_requirements: List[MappedReplacementOffResponse] = Field(default_factory=list)
    conflicts: List[MappedConflictResponse] = Field(default_factory=list)
    hard_constraint_errors: List[MappedConflictResponse] = Field(default_factory=list)
    diagnostic_shortages: List[MappedConflictResponse] = Field(default_factory=list)
    warnings: List[MappedConflictResponse] = Field(default_factory=list)
    preference_conflicts: List[MappedConflictResponse] = Field(default_factory=list)
    preference_outcomes: List[RosterPreferenceOutcomeResponse] = Field(default_factory=list)
    historical_context_status: Optional[HistoricalContextStatusResponse] = None
    summary: MappedResultSummaryResponse


# =============================================================================
# STEP 10A: PERSISTED ROSTER RUN LISTING & DETAIL SCHEMAS
# =============================================================================

class PersistedDayScheduleResponse(MappedDayScheduleResponse):
    """Persisted daily schedule enriched with day_schedule_id and pod details."""

    day_schedule_id: Optional[int] = None
    pod_code: Optional[str] = None
    pod_name: Optional[str] = None


class PersistedRosterAssignmentResponse(MappedRosterAssignmentResponse):
    """Persisted process assignment enriched with roster_assignment_id, pod, and role snapshot."""

    roster_assignment_id: Optional[int] = None
    assignment_role: Optional[str] = None
    role_source: str = "SNAPSHOT"
    pod_code: Optional[str] = None
    pod_name: Optional[str] = None


class PersistedConflictResponse(BaseModel):
    """Persisted conflict record retrieved from `roster_conflicts`."""

    model_config = ConfigDict(from_attributes=True)

    conflict_id: int
    conflict_code: str
    conflict_category: str
    severity: str
    message: str
    resolution_status: str
    employee_id: Optional[str] = None
    conflict_date: Optional[date] = None
    brand_id: Optional[str] = None
    process_id: Optional[str] = None
    shift_id: Optional[str] = None
    required_value: Optional[float] = None
    actual_value: Optional[float] = None
    created_at: Optional[datetime] = None


class PersistedWeeklyOffLedgerResponse(BaseModel):
    """Weekly-off ledger reconstructed safely from persisted `roster_runs.notes`."""

    employee_id: str
    prior_carry_forward_sevenths: int = 0
    boundary_week_prior_accrual_sevenths: int = 0
    current_period_accrual_sevenths: int = 0
    total_accrued_sevenths: int = 0
    gross_monthly_target_offs: int = 0
    actual_offs_already_taken: int = 0
    fixed_absorbed_adjustment: int = 0
    remaining_required_offs: int = 0
    ending_fractional_balance_sevenths: int = 0
    pending_replacement_offs_count: int = 0
    pending_replacement_sevenths: int = 0
    post_replacement_fractional_balance_sevenths: int = 0
    carried_pending_replacement_offs_count: int = 0
    current_period_pending_replacement_offs_count: int = 0
    weekly_breakdown: List[WeeklyOffWeekBreakdownResponse] = Field(default_factory=list)


class RosterRunListItemResponse(BaseModel):
    """Lightweight summary row for GET /api/v1/rosters/runs."""

    roster_run_id: int
    roster_name: str
    solver_engine: str = "v1"
    roster_month: date
    year: int
    month: int
    mode: str
    status: str
    solver_status: Optional[str] = None
    objective_value: Optional[float] = None
    solver_time_seconds: Optional[float] = None
    created_by: Optional[str] = None
    created_by_user_id: Optional[int] = None
    created_at: datetime
    published_at: Optional[datetime] = None
    region_code: str = "IN-MH"
    validation_status: str = "NOT_VALIDATED"
    independent_validation_completed: bool = False
    is_valid: bool = False
    is_publishable: bool = False
    publishability_reason: str = ""
    total_day_schedules: int = 0
    total_assignments: int = 0
    total_conflicts: int = 0
    total_shortage_headcount: int = 0
    pending_replacement_offs_count: int = 0
    metadata_warning: Optional[str] = None


class RosterRunListResponse(BaseModel):
    """Paginated response returned by GET /api/v1/rosters/runs."""

    items: List[RosterRunListItemResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class RosterRunDetailResponse(BaseModel):
    """Complete persisted roster payload returned by GET /api/v1/rosters/runs/{roster_run_id}."""

    roster_run_id: int
    roster_name: str
    solver_engine: str = "v1"
    roster_month: date
    year: int
    month: int
    start_date: date
    end_date: date
    mode: str
    status: str
    region_code: str
    created_by: Optional[str] = None
    created_by_user_id: Optional[int] = None
    created_at: datetime
    published_at: Optional[datetime] = None

    # Solver & Optimization Status
    solver_status: Optional[str] = None
    has_solution: bool
    solver_feasible: bool
    solver_optimal: bool
    objective_value: Optional[float] = None
    runtime_seconds: Optional[float] = None
    stage_results: List[StageExecutionResponse] = Field(default_factory=list)
    solver_statistics: Optional[SolverStatisticsResponse] = None

    # Independent Validation & Publishability Status
    pre_solver_valid: bool = False
    validation_status: str = "NOT_VALIDATED"
    independent_validation_completed: bool = False
    is_valid: bool = False
    is_publishable: bool = False
    publishability_reason: str = ""
    validation_error_count: int = 0
    validation_warning_count: int = 0
    validation_info_count: int = 0
    metadata_warning: Optional[str] = None

    # Reconstructed Operational Views
    day_schedules: List[PersistedDayScheduleResponse] = Field(default_factory=list)
    assignments: List[PersistedRosterAssignmentResponse] = Field(default_factory=list)
    coverage_results: List[MappedCoverageResultResponse] = Field(default_factory=list)
    employee_workloads: Dict[str, EmployeeWorkloadSummaryResponse] = Field(default_factory=dict)
    weekly_off_ledgers: Dict[str, PersistedWeeklyOffLedgerResponse] = Field(default_factory=dict)
    replacement_off_requirements: List[MappedReplacementOffResponse] = Field(default_factory=list)
    conflicts: List[PersistedConflictResponse] = Field(default_factory=list)
    hard_constraint_errors: List[PersistedConflictResponse] = Field(default_factory=list)
    diagnostic_shortages: List[PersistedConflictResponse] = Field(default_factory=list)
    warnings: List[PersistedConflictResponse] = Field(default_factory=list)
    preference_conflicts: List[PersistedConflictResponse] = Field(default_factory=list)
    preference_outcomes: List[RosterPreferenceOutcomeResponse] = Field(default_factory=list)
    historical_context_status: Optional[HistoricalContextStatusResponse] = None
    summary: MappedResultSummaryResponse


# =============================================================================
# STEP 10B: MANUAL OVERRIDE REQUEST & RESPONSE SCHEMAS
# =============================================================================

class RosterEditAssignmentInput(BaseModel):
    """Inline assignment target used when transitioning a day schedule to WORK."""

    brand_id: str = Field(..., min_length=1, max_length=20)
    process_id: str = Field(..., min_length=1, max_length=20)
    role_label: Optional[Literal["PRIMARY", "BACKUP", "TEMPORARY"]] = None


class RosterManualEditItem(BaseModel):
    """Single structured manual modification to a persisted roster schedule or assignment."""

    edit_type: Literal["DAY_STATUS", "SHIFT", "ASSIGNMENT"]
    employee_id: str = Field(..., min_length=1, max_length=20)
    work_date: date

    # Optional record identifiers referencing persisted rows in the run
    day_schedule_id: Optional[int] = Field(default=None, ge=1)
    roster_assignment_id: Optional[int] = Field(default=None, ge=1)

    # DAY_STATUS fields
    status: Optional[
        Literal["WORK", "WEEKLY_OFF", "HOLIDAY", "LEAVE", "COMP_OFF", "UNAVAILABLE", "UNSCHEDULED"]
    ] = None
    assignments: Optional[List[RosterEditAssignmentInput]] = None

    # SHIFT / DAY_STATUS / ASSIGNMENT shared shift target
    shift_id: Optional[str] = Field(default=None, max_length=20)

    # ASSIGNMENT fields
    action: Literal["ADD", "REPLACE", "UPDATE_ROLE", "REMOVE"] = "REPLACE"
    source_brand_id: Optional[str] = Field(default=None, max_length=20)
    source_process_id: Optional[str] = Field(default=None, max_length=20)
    brand_id: Optional[str] = Field(default=None, max_length=20)
    process_id: Optional[str] = Field(default=None, max_length=20)
    role_label: Optional[Literal["PRIMARY", "BACKUP", "TEMPORARY"]] = None

    reason: Optional[str] = Field(default=None, max_length=500)


class RosterOverridesRequest(BaseModel):
    """Batch request for manual roster editing + independent re-validation (Step 10B)."""

    edits: List[RosterManualEditItem] = Field(..., min_length=1, max_length=200)
    reason: Optional[str] = Field(default=None, max_length=1000)


class RosterChangeLogResponse(BaseModel):
    """Serialized audit log entry from `roster_change_logs`."""

    model_config = ConfigDict(from_attributes=True)

    change_log_id: int
    roster_run_id: int
    changed_by: Optional[str] = None
    changed_by_user_id: Optional[int] = None
    changer_snapshot: Optional[str] = None
    change_type: str
    entity_type: str
    entity_id: Optional[str] = None
    before_data: Optional[Dict[str, Any]] = None
    after_data: Optional[Dict[str, Any]] = None
    reason: Optional[str] = None
    created_at: datetime


class RosterOverrideResponse(RosterRunDetailResponse):
    """Updated roster run detail plus recorded manual-override audit entries."""

    applied_changes_count: int = 0
    change_logs: List[RosterChangeLogResponse] = Field(default_factory=list)


# =============================================================================
# STEP 10C: REPLACEMENT WEEKLY-OFF MANAGEMENT SCHEMAS
# =============================================================================

class ReplacementOffCandidateCheckResponse(BaseModel):
    """Live feasibility status for a candidate replacement weekly-off date."""

    candidate_date: date
    eligible: bool
    blocking_reasons: List[str] = Field(default_factory=list)
    coverage_impact: List[Dict[str, Any]] = Field(default_factory=list)


class ReplacementOffItemResponse(MappedReplacementOffResponse):
    """Authoritative Step 10C replacement weekly-off obligation with candidate diagnostics."""

    created_at: Optional[datetime] = None
    candidate_evaluations: List[ReplacementOffCandidateCheckResponse] = Field(default_factory=list)


class ReplacementOffListResponse(BaseModel):
    """Pageless summary list of replacement weekly-off obligations for a roster run."""

    roster_run_id: int
    year: int
    month: int
    total_count: int
    pending_count: int
    resolved_count: int
    items: List[ReplacementOffItemResponse] = Field(default_factory=list)


class ReplacementOffSelectRequest(BaseModel):
    """Manager request to resolve a pending replacement weekly-off obligation."""

    selected_replacement_date: date
    resolution_notes: Optional[str] = Field(default=None, max_length=1000)


class ReplacementOffResolutionResponse(BaseModel):
    """Transactional response returned after selecting a replacement weekly-off date."""

    obligation: ReplacementOffItemResponse
    roster_run_id: int
    origin_roster_run_id: int
    validation_status: str
    is_valid: bool
    is_publishable: bool
    publishability_reason: str
    pending_replacement_offs_count: int
    coverage_impact: List[Dict[str, Any]] = Field(default_factory=list)
    updated_day_schedule: Optional[PersistedDayScheduleResponse] = None
    removed_assignments_count: int = 0
    change_log: Optional[RosterChangeLogResponse] = None


# =============================================================================
# STEP 10D: ROSTER APPROVAL & PUBLISHING LIFECYCLE SCHEMAS
# =============================================================================

class RosterSubmitApprovalRequest(BaseModel):
    """Request payload to submit an eligible STRICT roster run for approval."""

    notes: Optional[str] = Field(default=None, max_length=1000)
    acknowledge_missing_prior_history: bool = False
    acknowledgement_reason: Optional[str] = Field(default=None, max_length=1000)


class RosterApproveRequest(BaseModel):
    """Request payload to record a POD_LEAD, OPERATIONS_MANAGER, or ADMIN approval."""

    pod_id: Optional[str] = Field(default=None, min_length=1, max_length=20)
    comments: Optional[str] = Field(default=None, max_length=1000)


class RosterRejectRequest(BaseModel):
    """Request payload to reject a submitted roster with a mandatory reason."""

    reason: str = Field(..., min_length=1, max_length=1000)
    pod_id: Optional[str] = Field(default=None, min_length=1, max_length=20)

    @field_validator("reason")
    @classmethod
    def _reason_non_empty(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Rejection reason must not be blank.")
        return stripped


class RosterPublishRequest(BaseModel):
    """Request payload to publish a fully approved roster run atomically."""

    notes: Optional[str] = Field(default=None, max_length=1000)
    acknowledge_missing_prior_history: bool = False
    acknowledgement_reason: Optional[str] = Field(default=None, max_length=1000)


class RosterApprovalRecordResponse(BaseModel):
    """Serialized approval workflow row enriched with pod details."""

    model_config = ConfigDict(from_attributes=True)

    approval_id: int
    roster_run_id: int
    submission_round: int
    approval_role: str
    pod_id: Optional[str] = None
    pod_code: Optional[str] = None
    pod_name: Optional[str] = None
    decision: str
    approver_user_id: Optional[int] = None
    approver_employee_id: Optional[str] = None
    approver_snapshot: Optional[str] = None
    submitted_by_user_id: Optional[int] = None
    submitted_by_snapshot: Optional[str] = None
    submitted_at: Optional[datetime] = None
    decided_at: Optional[datetime] = None
    comments: Optional[str] = None
    created_at: Optional[datetime] = None


class PendingApprovalItemResponse(RosterApprovalRecordResponse):
    """Pending approval queue entry enriched with roster period and permission context."""

    roster_name: str
    roster_month: date
    year: int
    month: int
    mode: str
    run_status: str
    region_code: str
    is_publishable: bool
    can_current_user_act: bool
    roster_detail_path: str


class PendingApprovalsListResponse(BaseModel):
    """Queue of rosters/slots awaiting review or final approval."""

    total: int
    items: List[PendingApprovalItemResponse] = Field(default_factory=list)


class RosterApprovalSummaryResponse(BaseModel):
    """Complete approval & publish-readiness summary for a roster run (with full detail when requested)."""

    roster_run_id: int
    roster_name: str
    solver_engine: str = "v1"
    roster_month: date
    year: int
    month: int
    mode: str
    run_status: str
    published_at: Optional[datetime] = None
    approval_status: str
    current_submission_round: int
    is_valid: bool
    is_publishable: bool
    publishability_reason: str
    required_pod_approvals: int
    completed_pod_approvals: int
    pending_pod_approvals: int
    ops_approval_decision: Optional[str] = None
    can_submit: bool
    can_publish: bool
    publishing_blockers: List[str] = Field(default_factory=list)
    current_round_approvals: List[RosterApprovalRecordResponse] = Field(default_factory=list)
    roster_detail: Optional[RosterRunDetailResponse] = None


class RosterApprovalHistoryResponse(BaseModel):
    """Full chronological approval rounds and APPROVAL/PUBLISH audit logs for a roster run."""

    roster_run_id: int
    current_submission_round: int
    approval_status: str
    approvals: List[RosterApprovalRecordResponse] = Field(default_factory=list)
    audit_logs: List[RosterChangeLogResponse] = Field(default_factory=list)


class RosterPublishResponse(BaseModel):
    """Response returned when a validated, fully approved roster is atomically published."""

    roster_run_id: int
    roster_name: str
    solver_engine: str = "v1"
    roster_month: date
    year: int
    month: int
    region_code: str
    status: str
    published_at: datetime
    superseded_run_ids: List[int] = Field(default_factory=list)
    validation_status: str
    is_valid: bool
    is_publishable: bool
    approval_status: str
    approvals: List[RosterApprovalRecordResponse] = Field(default_factory=list)
    change_log: Optional[RosterChangeLogResponse] = None



