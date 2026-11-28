import { apiClient } from './client';

// ==============================================================================
// 1. PROCESS WORKING RULES
// ==============================================================================

export interface ProcessWorkingRule {
  working_rule_id: string;
  brand_id: string;
  brand_name?: string;
  process_id: string;
  process_name?: string;
  monday: boolean;
  tuesday: boolean;
  wednesday: boolean;
  thursday: boolean;
  friday: boolean;
  saturday: boolean;
  sunday: boolean;
  public_holiday_policy: 'WORK' | 'CLOSED';
  effective_from: string;
  effective_to?: string | null;
  is_active: boolean;
}

export const getWorkingRules = async (params?: { brand_id?: string; process_id?: string; is_active?: boolean; target_date?: string }) => {
  const res = await apiClient.get<ProcessWorkingRule[]>('/working-rules', { params });
  return res.data;
};

export const createWorkingRule = async (data: Partial<ProcessWorkingRule>) => {
  const res = await apiClient.post<ProcessWorkingRule>('/working-rules', data);
  return res.data;
};

export const updateWorkingRule = async (id: string, data: Partial<ProcessWorkingRule>) => {
  const res = await apiClient.put<ProcessWorkingRule>(`/working-rules/${id}`, data);
  return res.data;
};

export const deleteWorkingRule = async (id: string) => {
  const res = await apiClient.delete(`/working-rules/${id}`);
  return res.data;
};


// ==============================================================================
// 2. COVERAGE REQUIREMENTS
// ==============================================================================

export interface CoverageRequirement {
  coverage_requirement_id: string;
  brand_id: string;
  brand_name?: string;
  process_id: string;
  process_name?: string;
  minimum_staff: number;
  maximum_staff?: number | null;
  required_hours_per_employee: number;
  effective_from: string;
  effective_to?: string | null;
  is_active: boolean;
}

export const getCoverageRequirements = async (params?: { brand_id?: string; process_id?: string; is_active?: boolean; target_date?: string }) => {
  const res = await apiClient.get<CoverageRequirement[]>('/coverage-requirements', { params });
  return res.data;
};

export const createCoverageRequirement = async (data: Partial<CoverageRequirement>) => {
  const res = await apiClient.post<CoverageRequirement>('/coverage-requirements', data);
  return res.data;
};

export const updateCoverageRequirement = async (id: string, data: Partial<CoverageRequirement>) => {
  const res = await apiClient.put<CoverageRequirement>(`/coverage-requirements/${id}`, data);
  return res.data;
};

export const deleteCoverageRequirement = async (id: string) => {
  const res = await apiClient.delete(`/coverage-requirements/${id}`);
  return res.data;
};


// ==============================================================================
// 3. PUBLIC HOLIDAYS
// ==============================================================================

export interface PublicHoliday {
  holiday_id: string;
  holiday_name: string;
  holiday_date: string;
  region_code: string;
  is_active: boolean;
}

export interface CompletenessReport {
  year: number;
  region_code: string;
  holiday_count: number;
  is_verified: boolean;
  warning_message?: string | null;
}

export const getHolidays = async (params?: { year?: number; month?: number; region_code?: string; is_active?: boolean }) => {
  const res = await apiClient.get<PublicHoliday[]>('/holidays', { params });
  return res.data;
};

export const getHolidayRegions = async () => {
  const res = await apiClient.get<string[]>('/holidays/regions');
  return res.data;
};

export const checkHolidayCompleteness = async (year: number, region_code: string) => {
  const res = await apiClient.get<CompletenessReport>('/holidays/completeness', { params: { year, region_code } });
  return res.data;
};

export const checkBrandProcessHoliday = async (check_date: string, brand_id: string, process_id: string) => {
  const res = await apiClient.get('/holidays/check-brand-process', { params: { check_date, brand_id, process_id } });
  return res.data;
};

export const createHoliday = async (data: Partial<PublicHoliday>) => {
  const res = await apiClient.post<PublicHoliday>('/holidays', data);
  return res.data;
};

export const updateHoliday = async (id: string, data: Partial<PublicHoliday>) => {
  const res = await apiClient.put<PublicHoliday>(`/holidays/${id}`, data);
  return res.data;
};

export const deleteHoliday = async (id: string) => {
  const res = await apiClient.delete(`/holidays/${id}`);
  return res.data;
};

export const importHolidaysCSV = async (file: File) => {
  const formData = new FormData();
  formData.append('file', file);
  const res = await apiClient.post('/holidays/import-csv', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  });
  return res.data;
};


// ==============================================================================
// 4. WEEKLY-OFF POLICIES
// ==============================================================================

export interface WeeklyOffPolicy {
  weekly_off_policy_id: string;
  employee_id: string;
  employee_name?: string;
  offs_per_week: number;
  policy_type: 'FIXED' | 'FLEXIBLE';
  fixed_weekdays: number[];
  effective_from: string;
  effective_to?: string | null;
  is_active: boolean;
}

export const getWeeklyOffPolicies = async (params?: { employee_id?: string; policy_type?: string; is_active?: boolean }) => {
  const res = await apiClient.get<WeeklyOffPolicy[]>('/weekly-off-policies', { params });
  return res.data;
};

export const createWeeklyOffPolicy = async (data: Partial<WeeklyOffPolicy>) => {
  const res = await apiClient.post<WeeklyOffPolicy>('/weekly-off-policies', data);
  return res.data;
};

export const updateWeeklyOffPolicy = async (id: string, data: Partial<WeeklyOffPolicy>) => {
  const res = await apiClient.put<WeeklyOffPolicy>(`/weekly-off-policies/${id}`, data);
  return res.data;
};

export const deleteWeeklyOffPolicy = async (id: string) => {
  const res = await apiClient.delete(`/weekly-off-policies/${id}`);
  return res.data;
};


// ==============================================================================
// 5. EMPLOYEE PREFERENCES
// ==============================================================================

export interface EmployeePreference {
  preference_id: string;
  employee_id: string;
  employee_name?: string;
  preference_type: 'PREFERRED_OFF' | 'PREFERRED_WORK' | 'PREFERRED_SHIFT';
  weekday?: number | null;
  specific_date?: string | null;
  preferred_shift_id?: string | null;
  shift_name?: string | null;
  weight: number;
  is_active: boolean;
}

export const getPreferences = async (params?: { employee_id?: string; weekday?: number; preference_type?: string; is_active?: boolean }) => {
  const res = await apiClient.get<EmployeePreference[]>('/employee-preferences', { params });
  return res.data;
};

export const createPreference = async (data: Partial<EmployeePreference>) => {
  const res = await apiClient.post<EmployeePreference>('/employee-preferences', data);
  return res.data;
};

export const updatePreference = async (id: string, data: Partial<EmployeePreference>) => {
  const res = await apiClient.put<EmployeePreference>(`/employee-preferences/${id}`, data);
  return res.data;
};

export const deletePreference = async (id: string) => {
  const res = await apiClient.delete(`/employee-preferences/${id}`);
  return res.data;
};


// ==============================================================================
// 6. LEAVE REQUESTS
// ==============================================================================

export interface LeaveRequest {
  leave_request_id: string;
  employee_id: string;
  employee_name?: string;
  start_date: string;
  end_date: string;
  leave_type: 'PLANNED' | 'SICK' | 'EMERGENCY' | 'OTHER';
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'CANCELLED';
  reason?: string | null;
  requested_at: string;
  approved_by?: string | null;
  approved_by_user_id?: number | null;
  decided_at?: string | null;
  approver_snapshot?: string | null;
  approver_name?: string | null;
  approver_username?: string | null;
  approver_role?: string | null;
}

export const getLeaveRequests = async (params?: { employee_id?: string; status?: string; start_date?: string; end_date?: string }) => {
  const res = await apiClient.get<LeaveRequest[]>('/leave-requests', { params });
  return res.data;
};

export const createLeaveRequest = async (data: Partial<LeaveRequest>) => {
  const res = await apiClient.post<LeaveRequest>('/leave-requests', data);
  return res.data;
};

export const updateLeaveRequest = async (id: string, data: Partial<LeaveRequest>) => {
  const res = await apiClient.put<LeaveRequest>(`/leave-requests/${id}`, data);
  return res.data;
};

export const approveLeaveRequest = async (id: string) => {
  const res = await apiClient.post<LeaveRequest>(`/leave-requests/${id}/approve`);
  return res.data;
};

export const rejectLeaveRequest = async (id: string, reason?: string) => {
  const res = await apiClient.post<LeaveRequest>(`/leave-requests/${id}/reject`, { reason });
  return res.data;
};

export const deleteLeaveRequest = async (id: string) => {
  const res = await apiClient.delete(`/leave-requests/${id}`);
  return res.data;
};


// ==============================================================================
// 7. EMPLOYEE AVAILABILITY
// ==============================================================================

export interface EmployeeAvailability {
  availability_id: string;
  employee_id: string;
  employee_name?: string;
  availability_date: string;
  availability_status: 'AVAILABLE' | 'UNAVAILABLE';
  reason?: string | null;
  source: 'EMPLOYEE' | 'MANAGER' | 'SYSTEM';
}

export const getAvailabilities = async (params?: { employee_id?: string; availability_status?: string; start_date?: string; end_date?: string }) => {
  const res = await apiClient.get<EmployeeAvailability[]>('/availability', { params });
  return res.data;
};

export const createAvailability = async (data: Partial<EmployeeAvailability>) => {
  const res = await apiClient.post<EmployeeAvailability>('/availability', data);
  return res.data;
};

export const updateAvailability = async (id: string, data: Partial<EmployeeAvailability>) => {
  const res = await apiClient.put<EmployeeAvailability>(`/availability/${id}`, data);
  return res.data;
};

export const deleteAvailability = async (id: string) => {
  const res = await apiClient.delete(`/availability/${id}`);
  return res.data;
};


// ==============================================================================
// 8. COMP-OFF MANAGEMENT
// ==============================================================================

export interface CompOff {
  comp_off_id: string;
  employee_id: string;
  employee_name?: string;
  comp_off_date: string;
  earned_date?: string | null;
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'USED' | 'EXPIRED';
  approved_by?: string | null;
  approved_by_user_id?: number | null;
  decided_at?: string | null;
  approver_snapshot?: string | null;
  approver_name?: string | null;
  approver_username?: string | null;
  approver_role?: string | null;
  reason?: string | null;
}

export const getCompOffs = async (params?: { employee_id?: string; status?: string }) => {
  const res = await apiClient.get<CompOff[]>('/comp-offs', { params });
  return res.data;
};

export const createCompOff = async (data: Partial<CompOff>) => {
  const res = await apiClient.post<CompOff>('/comp-offs', data);
  return res.data;
};

export const updateCompOff = async (id: string, data: Partial<CompOff>) => {
  const res = await apiClient.put<CompOff>(`/comp-offs/${id}`, data);
  return res.data;
};

export const approveCompOff = async (id: string) => {
  const res = await apiClient.post<CompOff>(`/comp-offs/${id}/approve`);
  return res.data;
};

export const rejectCompOff = async (id: string, reason?: string) => {
  const res = await apiClient.post<CompOff>(`/comp-offs/${id}/reject`, { reason });
  return res.data;
};

export const deleteCompOff = async (id: string) => {
  const res = await apiClient.delete(`/comp-offs/${id}`);
  return res.data;
};


// ==============================================================================
// 9. SHIFT MANAGEMENT
// ==============================================================================

export interface Shift {
  shift_id: string;
  shift_code: string;
  shift_name: string;
  start_time: string;
  end_time: string;
  break_minutes: number;
  is_active: boolean;
  is_overnight: boolean;
  duration_minutes: number;
  work_duration_hours: number;
}

export const getShifts = async (params?: { is_active?: boolean }) => {
  const res = await apiClient.get<Shift[]>('/shifts', { params });
  return res.data;
};

export const createShift = async (data: Partial<Shift>) => {
  const res = await apiClient.post<Shift>('/shifts', data);
  return res.data;
};

export const updateShift = async (id: string, data: Partial<Shift>) => {
  const res = await apiClient.put<Shift>(`/shifts/${id}`, data);
  return res.data;
};

export const toggleShiftStatus = async (id: string, is_active: boolean) => {
  const res = await apiClient.patch<Shift>(`/shifts/${id}/status`, null, { params: { is_active } });
  return res.data;
};

export const deleteShift = async (id: string) => {
  const res = await apiClient.delete(`/shifts/${id}`);
  return res.data;
};


// ==============================================================================
// 10. EMPLOYEE CAPACITY MANAGEMENT
// ==============================================================================

export interface EmployeeCapacity {
  capacity_id: string;
  employee_id: string;
  employee_name?: string;
  max_hours_per_day: number;
  max_hours_per_week: number;
  min_rest_hours_between_shifts: number;
  effective_from: string;
  effective_to?: string | null;
}

export interface CapacityAudit {
  total_active_employees: number;
  configured_count: number;
  missing_count: number;
  missing_employees: { employee_id: string; full_name: string; pod_id: string; status: string }[];
}

export const getCapacities = async (params?: { employee_id?: string; target_date?: string }) => {
  const res = await apiClient.get<EmployeeCapacity[]>('/employee-capacity', { params });
  return res.data;
};

export const auditMissingCapacities = async () => {
  const res = await apiClient.get<CapacityAudit>('/employee-capacity/audit');
  return res.data;
};

export const createCapacity = async (data: Partial<EmployeeCapacity>) => {
  const res = await apiClient.post<EmployeeCapacity>('/employee-capacity', data);
  return res.data;
};

export const updateCapacity = async (id: string, data: Partial<EmployeeCapacity>) => {
  const res = await apiClient.put<EmployeeCapacity>(`/employee-capacity/${id}`, data);
  return res.data;
};

export const deleteCapacity = async (id: string) => {
  const res = await apiClient.delete(`/employee-capacity/${id}`);
  return res.data;
};

