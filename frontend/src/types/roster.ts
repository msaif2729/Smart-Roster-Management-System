/**
 * TypeScript domain interfaces for DataStraw Module 3 (Rosters, Overrides,
 * Replacement Weekly Offs, Approvals, and Publishing), aligned strictly with
 * `backend/app/schemas/roster_schemas.py` and `backend/app/api/routes/rosters.py`.
 */

export type AssignmentRole = 'PRIMARY' | 'BACKUP' | 'TEMPORARY';
export type RosterMode = 'STRICT' | 'DIAGNOSTIC';
export type RosterRunStatus =
  | 'DRAFT'
  | 'GENERATING'
  | 'FEASIBLE'
  | 'OPTIMAL'
  | 'INFEASIBLE'
  | 'FAILED'
  | 'PUBLISHED'
  | 'SUPERSEDED';

export type DayScheduleStatus =
  | 'WORK'
  | 'WEEKLY_OFF'
  | 'HOLIDAY'
  | 'LEAVE'
  | 'COMP_OFF'
  | 'UNAVAILABLE'
  | 'UNSCHEDULED';

export type ValidationStatus =
  | 'PASSED'
  | 'PASSED_WITH_WARNINGS'
  | 'FAILED'
  | 'NOT_VALIDATED';

export type WeeklyOffQuotaMode = 'MINIMUM' | 'EXACT';
export type TrailingPartialWeekPolicy = 'PROPORTIONAL' | 'UNCONSTRAINED';
export type HolidayOnFixedOffPolicy = 'COMPENSATORY_ROLLOVER' | 'HOLIDAY_PRECEDENCE';
export type ReplacementOffStatus = 'PENDING_MANAGER_SELECTION' | 'RESOLVED';
export type ApprovalRole = 'POD_LEAD' | 'OPERATIONS_MANAGER' | 'ADMIN';
export type ApprovalDecision = 'PENDING' | 'APPROVED' | 'REJECTED';
export type RosterApprovalLifecycleStatus =
  | 'NOT_SUBMITTED'
  | 'PENDING_APPROVAL'
  | 'APPROVED'
  | 'REJECTED'
  | 'PUBLISHED'
  | 'SUPERSEDED'
  | 'INVALIDATED';

// =============================================================================
// SHARED & NESTED TELEMETRY / ROSTER MODELS
// =============================================================================

export type JsonPrimitive = string | number | boolean | null;
export type JsonValue = JsonPrimitive | JsonObject | JsonValue[];
export interface JsonObject {
  [key: string]: JsonValue | undefined;
}

export interface ValidationIssue {
  code: string;
  severity: string;
  category: string;
  message: string;
  is_blocking: boolean;
  employee_id?: string | null;
  conflict_date?: string | null;
  brand_id?: string | null;
  process_id?: string | null;
  shift_id?: string | null;
  details?: JsonObject | null;
}

export interface StageExecution {
  stage_index: number;
  stage_name: string;
  status: string;
  is_proven_optimal: boolean;
  objective_value?: number | null;
  best_objective_bound?: number | null;
  locked_bound?: number | null;
  optimality_gap_note?: string | null;
  runtime_seconds: number;
  wall_time_seconds: number;
  num_conflicts: number;
  num_branches: number;
  executed: boolean;
}

export interface SolverStatistics {
  total_runtime_seconds: number;
  total_solver_wall_time_seconds: number;
  total_conflicts: number;
  total_branches: number;
  num_employees: number;
  num_dates: number;
  total_shifts_assigned: number;
  total_process_allocations: number;
  total_backup_allocations: number;
  total_temporary_allocations: number;
  total_shortage_headcount: number;
  shortage_events_count: number;
  employee_shift_counts: Record<string, number>;
  status_counts: Record<string, number>;
  stage_0_shortage_min?: number | null;
  stage_1_shifts_min?: number | null;
  stage_2_backups_min?: number | null;
  stage_2_temporary_min?: number | null;
  stage_3_allocations_min?: number | null;
  stage_4_penalty_min?: number | null;
  stages_required: number;
  stages_completed: number;
  stages_optimal: number;
  all_required_stages_optimal: boolean;
  non_optimal_stage_indices: number[];
}

export interface MappedDaySchedule {
  employee_id: string;
  employee_code: string;
  full_name: string;
  pod_id?: string | null;
  work_date: string;
  status: DayScheduleStatus | string;
  shift_id?: string | null;
  shift_code?: string | null;
  shift_name?: string | null;
  assigned_hours: number;
  assigned_minutes: number;
  shift_net_hours: number;
  shift_net_minutes: number;
  buffer_hours: number;
  buffer_minutes: number;
  absence_source_id?: string | null;
  has_conflict: boolean;
}

export interface PersistedDaySchedule extends MappedDaySchedule {
  day_schedule_id?: number | null;
  pod_code?: string | null;
  pod_name?: string | null;
}

export interface MappedRosterAssignment {
  employee_id: string;
  employee_code: string;
  full_name: string;
  pod_id?: string | null;
  work_date: string;
  brand_id: string;
  brand_code: string;
  brand_name: string;
  process_id: string;
  process_code: string;
  process_name: string;
  shift_id: string;
  shift_code?: string | null;
  shift_name?: string | null;
  assignment_status: string;
  assigned_hours: number;
  assigned_minutes: number;
  is_backup: boolean;
  role_label: AssignmentRole | string;
  is_manual_override: boolean;
}

export interface PersistedRosterAssignment extends MappedRosterAssignment {
  roster_assignment_id?: number | null;
  assignment_role?: AssignmentRole | null;
  role_source: string;
  pod_code?: string | null;
  pod_name?: string | null;
}

export interface MappedCoverageResult {
  brand_id: string;
  brand_code: string;
  brand_name: string;
  process_id: string;
  process_code: string;
  process_name: string;
  work_date: string;
  is_operating: boolean;
  minimum_staff: number;
  maximum_staff?: number | null;
  assigned_staff: number;
  assigned_employee_ids: string[];
  required_hours_per_employee: number;
  shortage_headcount: number;
  overstaffed_headcount: number;
  coverage_status: string;
}

export interface CoverageImpactItem {
  brand_id: string;
  process_id: string;
  work_date: string;
  is_operating: boolean;
  minimum_staff: number;
  maximum_staff?: number | null;
  before_assigned_staff: number;
  proposed_assigned_staff: number;
  before_shortage: number;
  proposed_shortage: number;
  proposed_status: string;
}

export interface EmployeeWorkloadSummary {
  employee_id: string;
  employee_code: string;
  full_name: string;
  pod_id?: string | null;
  work_days: number;
  weekly_off_days: number;
  holiday_days: number;
  leave_days: number;
  comp_off_days: number;
  unavailable_days: number;
  unscheduled_days: number;
  total_shift_net_hours: number;
  total_allocated_workload_hours: number;
  total_buffer_hours: number;
  total_process_allocations: number;
  backup_allocation_count: number;
  shift_counts: Record<string, number>;
  preferences_evaluated: number;
  preferences_satisfied: number;
  preferences_unmet: number;
}

export interface WeeklyOffWeekBreakdown {
  iso_year: number;
  iso_week: number;
  dates_in_month: string[];
  accrued_sevenths: number;
  prior_boundary_offs_credited: number;
  required_offs_in_month: number;
  available_non_absent_days: number;
  fixed_off_days_count: number;
  fixed_absorbed_count: number;
  pending_replacement_offs_count: number;
}

export interface EmployeeWeeklyOffLedger {
  employee_id: string;
  prior_carry_forward_sevenths: number;
  boundary_week_prior_accrual_sevenths: number;
  current_period_accrual_sevenths: number;
  total_accrued_sevenths: number;
  gross_monthly_target_offs: number;
  actual_offs_already_taken: number;
  fixed_absorbed_adjustment: number;
  remaining_required_offs: number;
  ending_fractional_balance_sevenths: number;
  pending_replacement_offs_count: number;
  pending_replacement_sevenths: number;
  post_replacement_fractional_balance_sevenths: number;
  carried_pending_replacement_offs_count: number;
  current_period_pending_replacement_offs_count: number;
  weekly_breakdown: WeeklyOffWeekBreakdown[];
}

export interface MappedConflict {
  conflict_code: string;
  conflict_category: string;
  severity: string;
  message: string;
  resolution_status: string;
  employee_id?: string | null;
  conflict_date?: string | null;
  brand_id?: string | null;
  process_id?: string | null;
  shift_id?: string | null;
  required_value?: number | null;
  actual_value?: number | null;
  source_stages: string[];
  details?: JsonObject | null;
}

export interface PersistedConflict {
  conflict_id: number;
  conflict_code: string;
  conflict_category: string;
  severity: string;
  message: string;
  resolution_status: string;
  employee_id?: string | null;
  conflict_date?: string | null;
  brand_id?: string | null;
  process_id?: string | null;
  shift_id?: string | null;
  required_value?: number | null;
  actual_value?: number | null;
  created_at?: string | null;
}

export interface MappedResultSummary {
  num_employees: number;
  num_dates: number;
  total_day_schedules: number;
  status_counts: Record<string, number>;
  total_assignments: number;
  primary_assignments: number;
  backup_assignments: number;
  temporary_assignments: number;
  operating_coverage_slots: number;
  coverage_met_slots: number;
  coverage_understaffed_slots: number;
  coverage_overstaffed_slots: number;
  total_shortage_headcount: number;
  total_conflicts: number;
  hard_error_count: number;
  diagnostic_shortage_count: number;
  warning_count: number;
  preference_conflict_count: number;
  pending_replacement_offs_count: number;
  preferences_evaluated: number;
  preferences_satisfied: number;
  preferences_unmet: number;
}

// =============================================================================
// ROSTER GENERATION & PERSISTED RUN INTERFACES (STEPS 8-10A)
// =============================================================================

export interface PendingReplacementObligationInput {
  employee_id: string;
  holiday_date: string;
  holiday_id?: string | null;
  holiday_name?: string | null;
  status?: 'PENDING_MANAGER_SELECTION';
  auto_approved_comp_off?: boolean;
  reason?: string;
}

export interface PriorMonthEmployeeContextInput {
  employee_id: string;
  carry_forward_sevenths?: number;
  boundary_week_prior_days?: number;
  boundary_week_prior_accrual_sevenths?: number;
  boundary_week_actual_offs?: number;
  boundary_week_actual_work_minutes?: number;
  boundary_week_prior_weekly_cap_minutes?: number | null;
  has_published_history?: boolean;
  carried_pending_replacement_offs?: PendingReplacementObligationInput[];
}

export interface RosterGenerationRequest {
  year: number;
  month: number;
  mode?: RosterMode;
  region_code?: string;
  roster_name?: string | null;
  allow_multi_brand_per_shift?: boolean;
  max_brands_per_employee_per_day?: number | null;
  weekly_off_quota_mode?: WeeklyOffQuotaMode;
  capacity_counts_full_shift_hours?: boolean;
  trailing_partial_week_policy?: TrailingPartialWeekPolicy;
  holiday_on_fixed_off_policy?: HolidayOnFixedOffPolicy;
  max_time_in_seconds?: number;
  stage_time_limits?: Record<number, number>;
  num_workers?: number;
  random_seed?: number | null;
  relative_gap_limit?: number | null;
  enable_lexicographic_optimization?: boolean;
  max_stage?: number;
  prior_month_context?: Record<string, PriorMonthEmployeeContextInput> | null;
}

export interface RosterGenerationResponse {
  roster_run_id: number;
  roster_name: string;
  persisted: boolean;
  created_at: string;
  published_at?: string | null;
  year: number;
  month: number;
  start_date: string;
  end_date: string;
  mode: RosterMode | string;
  region_code: string;
  recommended_run_status: RosterRunStatus | string;
  is_valid: boolean;
  is_publishable: boolean;
  publishability_reason: string;
  pre_solver_valid: boolean;
  pre_solver_blocking_errors: ValidationIssue[];
  pre_solver_warnings: ValidationIssue[];
  solver_status: string;
  has_solution: boolean;
  solver_feasible: boolean;
  solver_optimal: boolean;
  objective_value?: number | null;
  runtime_seconds: number;
  stage_results: StageExecution[];
  solver_statistics: SolverStatistics;
  validation_status: ValidationStatus | string;
  independent_validation_completed: boolean;
  validation_error_count: number;
  validation_warning_count: number;
  validation_info_count: number;
  day_schedules: MappedDaySchedule[];
  assignments: MappedRosterAssignment[];
  coverage_results: MappedCoverageResult[];
  employee_workloads: Record<string, EmployeeWorkloadSummary>;
  weekly_off_ledgers: Record<string, EmployeeWeeklyOffLedger>;
  replacement_off_requirements: MappedReplacementOffRequirement[];
  conflicts: MappedConflict[];
  hard_constraint_errors: MappedConflict[];
  diagnostic_shortages: MappedConflict[];
  warnings: MappedConflict[];
  preference_conflicts: MappedConflict[];
  summary: MappedResultSummary;
}

export interface RosterRunListParams {
  year?: number;
  month?: number;
  mode?: RosterMode;
  status?: RosterRunStatus;
  page?: number;
  page_size?: number;
}

export interface RosterRunListItem {
  roster_run_id: number;
  roster_name: string;
  roster_month: string;
  year: number;
  month: number;
  mode: RosterMode | string;
  status: RosterRunStatus | string;
  solver_status?: string | null;
  objective_value?: number | null;
  solver_time_seconds?: number | null;
  created_by?: string | null;
  created_by_user_id?: number | null;
  created_at: string;
  published_at?: string | null;
  region_code: string;
  validation_status: ValidationStatus | string;
  independent_validation_completed: boolean;
  is_valid: boolean;
  is_publishable: boolean;
  publishability_reason: string;
  total_day_schedules: number;
  total_assignments: number;
  total_conflicts: number;
  total_shortage_headcount: number;
  pending_replacement_offs_count: number;
  metadata_warning?: string | null;
}

export interface RosterRunListResponse {
  items: RosterRunListItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface RosterRunDetailResponse {
  roster_run_id: number;
  roster_name: string;
  roster_month: string;
  year: number;
  month: number;
  start_date: string;
  end_date: string;
  mode: RosterMode | string;
  status: RosterRunStatus | string;
  region_code: string;
  created_by?: string | null;
  created_by_user_id?: number | null;
  created_at: string;
  published_at?: string | null;
  solver_status?: string | null;
  has_solution: boolean;
  solver_feasible: boolean;
  solver_optimal: boolean;
  objective_value?: number | null;
  runtime_seconds?: number | null;
  stage_results: StageExecution[];
  solver_statistics?: SolverStatistics | null;
  pre_solver_valid: boolean;
  validation_status: ValidationStatus | string;
  independent_validation_completed: boolean;
  is_valid: boolean;
  is_publishable: boolean;
  publishability_reason: string;
  validation_error_count: number;
  validation_warning_count: number;
  validation_info_count: number;
  metadata_warning?: string | null;
  day_schedules: PersistedDaySchedule[];
  assignments: PersistedRosterAssignment[];
  coverage_results: MappedCoverageResult[];
  employee_workloads: Record<string, EmployeeWorkloadSummary>;
  weekly_off_ledgers: Record<string, EmployeeWeeklyOffLedger>;
  replacement_off_requirements: MappedReplacementOffRequirement[];
  conflicts: PersistedConflict[];
  hard_constraint_errors: PersistedConflict[];
  diagnostic_shortages: PersistedConflict[];
  warnings: PersistedConflict[];
  preference_conflicts: PersistedConflict[];
  summary: MappedResultSummary;
}

// =============================================================================
// MANUAL OVERRIDE INTERFACES (STEP 10B)
// =============================================================================

export interface RosterEditAssignmentInput {
  brand_id: string;
  process_id: string;
  role_label?: AssignmentRole | null;
}

export interface RosterManualEditItem {
  edit_type: 'DAY_STATUS' | 'SHIFT' | 'ASSIGNMENT';
  employee_id: string;
  work_date: string;
  day_schedule_id?: number | null;
  roster_assignment_id?: number | null;
  status?: DayScheduleStatus | null;
  assignments?: RosterEditAssignmentInput[] | null;
  shift_id?: string | null;
  action?: 'ADD' | 'REPLACE' | 'UPDATE_ROLE' | 'REMOVE';
  source_brand_id?: string | null;
  source_process_id?: string | null;
  brand_id?: string | null;
  process_id?: string | null;
  role_label?: AssignmentRole | null;
  reason?: string | null;
}

export interface RosterOverridesRequest {
  edits: RosterManualEditItem[];
  reason?: string | null;
}

export interface RosterChangeLog {
  change_log_id: number;
  roster_run_id: number;
  changed_by?: string | null;
  changed_by_user_id?: number | null;
  changer_snapshot?: string | null;
  change_type: string;
  entity_type: string;
  entity_id?: string | null;
  before_data?: JsonObject | null;
  after_data?: JsonObject | null;
  reason?: string | null;
  created_at: string;
}

export interface RosterOverrideResponse extends RosterRunDetailResponse {
  applied_changes_count: number;
  change_logs: RosterChangeLog[];
}

// =============================================================================
// REPLACEMENT WEEKLY-OFF INTERFACES (STEP 10C)
// =============================================================================

export interface MappedReplacementOffRequirement {
  employee_id: string;
  employee_code: string;
  full_name: string;
  holiday_date: string;
  holiday_id?: string | null;
  holiday_name?: string | null;
  status: ReplacementOffStatus | string;
  auto_approved_comp_off: boolean;
  is_carried_over: boolean;
  eligible_candidate_dates: string[];
  requires_carry_forward_review: boolean;
  reason: string;
  validation_checks_required: string[];
  obligation_id?: number | null;
  origin_roster_run_id?: number | null;
  roster_run_id?: number | null;
  original_fixed_weekly_off_date?: string | null;
  selected_replacement_date?: string | null;
  resolved_by_user_id?: number | null;
  resolved_by_employee_id?: string | null;
  resolver_snapshot?: string | null;
  resolved_at?: string | null;
  resolution_notes?: string | null;
  validation_warnings: string[];
}

export interface ReplacementOffCandidateCheck {
  candidate_date: string;
  eligible: boolean;
  blocking_reasons: string[];
  coverage_impact: CoverageImpactItem[];
}

export interface ReplacementOffItem extends MappedReplacementOffRequirement {
  created_at?: string | null;
  candidate_evaluations: ReplacementOffCandidateCheck[];
}

export interface ReplacementOffListParams {
  status?: ReplacementOffStatus;
  employee_id?: string;
}

export interface ReplacementOffListResponse {
  roster_run_id: number;
  year: number;
  month: number;
  total_count: number;
  pending_count: number;
  resolved_count: number;
  items: ReplacementOffItem[];
}

export interface ReplacementOffSelectRequest {
  selected_replacement_date: string;
  resolution_notes?: string | null;
}

export interface ReplacementOffResolutionResponse {
  obligation: ReplacementOffItem;
  roster_run_id: number;
  origin_roster_run_id: number;
  validation_status: ValidationStatus | string;
  is_valid: boolean;
  is_publishable: boolean;
  publishability_reason: string;
  pending_replacement_offs_count: number;
  coverage_impact: CoverageImpactItem[];
  updated_day_schedule?: PersistedDaySchedule | null;
  removed_assignments_count: number;
  change_log?: RosterChangeLog | null;
}

// =============================================================================
// APPROVAL & PUBLISHING INTERFACES (STEP 10D)
// =============================================================================

export interface RosterSubmitApprovalRequest {
  notes?: string | null;
}

export interface RosterApproveRequest {
  pod_id?: string | null;
  comments?: string | null;
}

export interface RosterRejectRequest {
  reason: string;
  pod_id?: string | null;
}

export interface RosterPublishRequest {
  notes?: string | null;
}

export interface RosterApprovalRecord {
  approval_id: number;
  roster_run_id: number;
  submission_round: number;
  approval_role: ApprovalRole | string;
  pod_id?: string | null;
  pod_code?: string | null;
  pod_name?: string | null;
  decision: ApprovalDecision | string;
  approver_user_id?: number | null;
  approver_employee_id?: string | null;
  approver_snapshot?: string | null;
  submitted_by_user_id?: number | null;
  submitted_by_snapshot?: string | null;
  submitted_at?: string | null;
  decided_at?: string | null;
  comments?: string | null;
  created_at?: string | null;
}

export interface PendingApprovalItem extends RosterApprovalRecord {
  roster_name: string;
  roster_month: string;
  year: number;
  month: number;
  mode: RosterMode | string;
  run_status: RosterRunStatus | string;
  region_code: string;
  is_publishable: boolean;
  can_current_user_act: boolean;
  roster_detail_path: string;
}

export interface PendingApprovalsListParams {
  pod_id?: string;
  approval_role?: ApprovalRole;
  roster_run_id?: number;
}

export interface PendingApprovalsListResponse {
  total: number;
  items: PendingApprovalItem[];
}

export interface RosterApprovalSummaryResponse {
  roster_run_id: number;
  roster_name: string;
  roster_month: string;
  year: number;
  month: number;
  mode: RosterMode | string;
  run_status: RosterRunStatus | string;
  published_at?: string | null;
  approval_status: RosterApprovalLifecycleStatus | string;
  current_submission_round: number;
  is_valid: boolean;
  is_publishable: boolean;
  publishability_reason: string;
  required_pod_approvals: number;
  completed_pod_approvals: number;
  pending_pod_approvals: number;
  ops_approval_decision?: ApprovalDecision | string | null;
  can_submit: boolean;
  can_publish: boolean;
  publishing_blockers: string[];
  current_round_approvals: RosterApprovalRecord[];
  roster_detail?: RosterRunDetailResponse | null;
}

export interface RosterApprovalHistoryResponse {
  roster_run_id: number;
  current_submission_round: number;
  approval_status: RosterApprovalLifecycleStatus | string;
  approvals: RosterApprovalRecord[];
  audit_logs: RosterChangeLog[];
}

export interface RosterPublishResponse {
  roster_run_id: number;
  roster_name: string;
  roster_month: string;
  year: number;
  month: number;
  region_code: string;
  status: RosterRunStatus | string;
  published_at: string;
  superseded_run_ids: number[];
  validation_status: ValidationStatus | string;
  is_valid: boolean;
  is_publishable: boolean;
  approval_status: string;
  approvals: RosterApprovalRecord[];
  change_log?: RosterChangeLog | null;
}

// =============================================================================
// STRUCTURED BACKEND ERROR INTERFACES
// =============================================================================

export interface RosterValidationViolation {
  code: string;
  severity?: string;
  category?: string;
  message: string;
  employee_id?: string | null;
  conflict_date?: string | null;
  brand_id?: string | null;
  process_id?: string | null;
  shift_id?: string | null;
  details?: JsonObject | null;
}

export interface ApiDetailObject {
  code?: string;
  message?: string;
  roster_run_id?: number;
  obligation_id?: number;
  is_valid?: boolean;
  is_publishable?: boolean;
  error_count?: number;
  blockers?: string[];
  errors?: ValidationIssue[];
  warnings?: ValidationIssue[];
  violations?: RosterValidationViolation[];
  coverage_impact?: CoverageImpactItem[];
}

export interface PydanticValidationErrorItem {
  type?: string;
  loc?: Array<string | number>;
  msg: string;
}

export interface NormalizedApiError {
  status: number;
  code: string;
  message: string;
  isNetworkError: boolean;
  isTimeout: boolean;
  rosterRunId?: number;
  obligationId?: number;
  blockers: string[];
  violations: RosterValidationViolation[];
  validationErrors: ValidationIssue[];
  coverageImpact: CoverageImpactItem[];
  rawDetail?: string | ApiDetailObject | PydanticValidationErrorItem[] | null;
}
