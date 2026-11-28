import axios from 'axios';

export const AUTH_TOKEN_STORAGE_KEY = 'datastraw_jwt';
export const DEFAULT_API_TIMEOUT_MS = 15000;
export const ROSTER_GENERATION_TIMEOUT_MS = 180000;

function normalizeApiBaseUrl(rawUrl?: string): string {
  const fallback = 'http://localhost:8000/api/v1';
  const trimmed = (rawUrl || '').trim().replace(/\/+$/, '');
  if (!trimmed) {
    return fallback;
  }
  return trimmed.endsWith('/api/v1') ? trimmed : `${trimmed}/api/v1`;
}

function resolveEnvApiUrl(): string | undefined {
  const viteEnv = typeof import.meta !== 'undefined' ? import.meta.env : undefined;
  const globalProcess = (
    globalThis as { process?: { env?: Record<string, string | undefined> } }
  ).process;
  const nodeEnv = globalProcess?.env?.VITE_API_BASE_URL || globalProcess?.env?.VITE_API_URL;
  return viteEnv?.VITE_API_BASE_URL || viteEnv?.VITE_API_URL || nodeEnv;
}

export const API_BASE_URL = normalizeApiBaseUrl(resolveEnvApiUrl());

export function getStoredAuthToken(): string | null {
  if (typeof localStorage === 'undefined') {
    return null;
  }
  return localStorage.getItem(AUTH_TOKEN_STORAGE_KEY);
}

export function setStoredAuthToken(token: string): void {
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token);
  }
  apiClient.defaults.headers.common['Authorization'] = `Bearer ${token}`;
}

export function clearStoredAuthToken(): void {
  if (typeof localStorage !== 'undefined') {
    localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY);
  }
  delete apiClient.defaults.headers.common['Authorization'];
}

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: DEFAULT_API_TIMEOUT_MS,
});

// Centralized JWT request interceptor using existing storage key
apiClient.interceptors.request.use((config) => {
  const token = getStoredAuthToken();
  if (token && !config.headers.Authorization) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Clear stale JWT on 401 from non-login endpoints and emit event for listeners
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const requestUrl = String(error?.config?.url || '');
    if (status === 401 && !requestUrl.includes('/auth/login')) {
      clearStoredAuthToken();
      if (typeof window !== 'undefined' && typeof CustomEvent !== 'undefined') {
        window.dispatchEvent(new CustomEvent('datastraw:unauthorized'));
      }
    }
    return Promise.reject(error);
  }
);

// ==============================================================================
// TYPES
// ==============================================================================

export interface HealthData {
  status: string;
  database: string;
  timestamp: string;
  table_counts: Record<string, number>;
  message: string;
}

export interface TableSummaryData {
  total_tables: number;
  counts: Record<string, number>;
}

export interface QualificationBrief {
  qualification_id: string;
  process_id: string;
  process_code?: string;
  process_name?: string;
  proficiency_level: string;
  is_active: boolean;
  certified_on?: string;
}

export interface AssignmentBrief {
  assignment_id: string;
  brand_id: string;
  brand_name?: string;
  process_id: string;
  process_code?: string;
  assignment_type: string;
  priority: number;
  valid_from: string;
  valid_to?: string;
  is_active: boolean;
  notes?: string;
}

export interface Employee {
  employee_id: string;
  employee_code: string;
  first_name: string;
  last_name?: string;
  full_name?: string;
  email: string;
  pod_id?: string;
  pod_name?: string;
  employment_status: string;
  employment_type: string;
  daily_capacity_hours: number;
  weekly_capacity_hours: number;
  hire_date?: string;
  notes?: string;
  created_at: string;
  updated_at: string;
}

export interface EmployeeDetail extends Employee {
  qualifications: QualificationBrief[];
  assignments: AssignmentBrief[];
}

export interface PodMemberBrief {
  employee_id: string;
  employee_code: string;
  first_name: string;
  last_name?: string;
  email: string;
  employment_status: string;
}

export interface Pod {
  pod_id: string;
  pod_code: string;
  pod_name: string;
  lead_employee_id?: string;
  lead_name?: string;
  description?: string;
  member_count: number;
  created_at: string;
}

export interface PodDetail extends Pod {
  members: PodMemberBrief[];
}

export interface Brand {
  brand_id: string;
  brand_code: string;
  brand_name: string;
  staffing_type: string;
  region_code: string;
  timezone: string;
  active: boolean;
  description?: string;
  created_at: string;
  assigned_employee_count: number;
}

export interface BrandDetail extends Brand {
  assignments: AssignmentBrief[];
}

export interface Process {
  process_id: string;
  process_code: string;
  process_name: string;
  description?: string;
  default_daily_hours: number;
  active: boolean;
  created_at: string;
  qualified_employee_count: number;
}

export interface Assignment {
  assignment_id: string;
  employee_id: string;
  employee_name?: string;
  brand_id: string;
  brand_name?: string;
  process_id: string;
  process_code?: string;
  assignment_type: string;
  priority: number;
  valid_from: string;
  valid_to?: string;
  is_active: boolean;
  notes?: string;
}

export interface Qualification {
  qualification_id: string;
  employee_id: string;
  process_id: string;
  process_code?: string;
  process_name?: string;
  proficiency_level: string;
  is_active: boolean;
  certified_on?: string;
}

// ==============================================================================
// API CALLS
// ==============================================================================

export const fetchHealth = async (): Promise<HealthData> => {
  const res = await apiClient.get<HealthData>('/health');
  return res.data;
};

export const fetchTableSummary = async (): Promise<TableSummaryData> => {
  const res = await apiClient.get<TableSummaryData>('/test/summary');
  return res.data;
};

// Employees
export const fetchEmployees = async (params?: { search?: string; pod_id?: string; status?: string; skip?: number; limit?: number }) => {
  const res = await apiClient.get<{ total: number; items: Employee[] }>('/employees', { params });
  return res.data;
};

export const fetchEmployeeDetail = async (id: string): Promise<EmployeeDetail> => {
  const res = await apiClient.get<EmployeeDetail>(`/employees/${id}`);
  return res.data;
};

export const createEmployee = async (data: Partial<Employee>): Promise<Employee> => {
  const res = await apiClient.post<Employee>('/employees', data);
  return res.data;
};

export const updateEmployee = async (id: string, data: Partial<Employee>): Promise<Employee> => {
  const res = await apiClient.put<Employee>(`/employees/${id}`, data);
  return res.data;
};

export const patchEmployeeStatus = async (id: string, status: string): Promise<Employee> => {
  const res = await apiClient.patch<Employee>(`/employees/${id}/status`, null, { params: { status_val: status } });
  return res.data;
};

export const getEmployees = async (): Promise<Employee[]> => {
  const res = await apiClient.get<{ total: number; items: Employee[] }>('/employees', { params: { limit: 100 } });
  return (res.data.items || []).map(e => ({
    ...e,
    full_name: e.full_name || `${e.first_name} ${e.last_name || ''}`.trim()
  }));
};

// Pods
export const fetchPods = async (): Promise<Pod[]> => {
  const res = await apiClient.get<Pod[]>('/pods');
  return res.data;
};

export const fetchPodDetail = async (id: string): Promise<PodDetail> => {
  const res = await apiClient.get<PodDetail>(`/pods/${id}`);
  return res.data;
};

export const createPod = async (data: Partial<Pod>): Promise<Pod> => {
  const res = await apiClient.post<Pod>('/pods', data);
  return res.data;
};

export const updatePod = async (id: string, data: Partial<Pod>): Promise<Pod> => {
  const res = await apiClient.put<Pod>(`/pods/${id}`, data);
  return res.data;
};

// Brands
export const fetchBrands = async (params?: { search?: string; staffing_type?: string; active?: boolean; skip?: number; limit?: number }) => {
  const res = await apiClient.get<{ total: number; items: Brand[] }>('/brands', { params });
  return res.data;
};

export const fetchBrandDetail = async (id: string): Promise<BrandDetail> => {
  const res = await apiClient.get<BrandDetail>(`/brands/${id}`);
  return res.data;
};

export const createBrand = async (data: Partial<Brand>): Promise<Brand> => {
  const res = await apiClient.post<Brand>('/brands', data);
  return res.data;
};

export const updateBrand = async (id: string, data: Partial<Brand>): Promise<Brand> => {
  const res = await apiClient.put<Brand>(`/brands/${id}`, data);
  return res.data;
};

export const patchBrandStatus = async (id: string, active: boolean): Promise<Brand> => {
  const res = await apiClient.patch<Brand>(`/brands/${id}/status`, null, { params: { active } });
  return res.data;
};

export const getBrands = async (): Promise<Brand[]> => {
  const res = await apiClient.get<{ total: number; items: Brand[] }>('/brands', { params: { limit: 100 } });
  return res.data.items || [];
};

// Processes
export const fetchProcesses = async (active?: boolean): Promise<Process[]> => {
  const res = await apiClient.get<Process[]>('/processes', { params: { active } });
  return res.data;
};

export const createProcess = async (data: Partial<Process>): Promise<Process> => {
  const res = await apiClient.post<Process>('/processes', data);
  return res.data;
};

export const updateProcess = async (id: string, data: Partial<Process>): Promise<Process> => {
  const res = await apiClient.put<Process>(`/processes/${id}`, data);
  return res.data;
};

export const getProcesses = async (): Promise<Process[]> => {
  return await fetchProcesses();
};

// Assignments
export const fetchAssignments = async (params?: { employee_id?: string; brand_id?: string; process_id?: string; assignment_type?: string; is_active?: boolean; skip?: number; limit?: number }) => {
  const res = await apiClient.get<{ total: number; items: Assignment[] }>('/assignments', { params });
  return res.data;
};

export const createAssignment = async (data: Partial<Assignment>): Promise<Assignment> => {
  const res = await apiClient.post<Assignment>('/assignments', data);
  return res.data;
};

export const updateAssignment = async (id: string, data: Partial<Assignment>): Promise<Assignment> => {
  const res = await apiClient.put<Assignment>(`/assignments/${id}`, data);
  return res.data;
};

export const deleteAssignment = async (id: string): Promise<void> => {
  await apiClient.delete(`/assignments/${id}`);
};

// Qualifications
export const fetchQualifications = async (params?: { employee_id?: string; process_id?: string; is_active?: boolean }) => {
  const res = await apiClient.get<Qualification[]>('/qualifications', { params });
  return res.data;
};

export const createQualification = async (data: Partial<Qualification>): Promise<Qualification> => {
  const res = await apiClient.post<Qualification>('/qualifications', data);
  return res.data;
};

export const updateQualification = async (id: string, data: Partial<Qualification>): Promise<Qualification> => {
  const res = await apiClient.put<Qualification>(`/qualifications/${id}`, data);
  return res.data;
};

export const deleteQualification = async (id: string): Promise<void> => {
  await apiClient.delete(`/qualifications/${id}`);
};

// ==============================================================================
// USERS (ADMIN ONLY)
// ==============================================================================

export interface AppUserData {
  user_id: number;
  username: string;
  email: string;
  role: string;
  employee_id?: string | null;
  is_active: boolean;
  created_at?: string;
}

export const fetchUsers = async (): Promise<AppUserData[]> => {
  const res = await apiClient.get<AppUserData[]>('/users');
  return res.data;
};

export const createUser = async (data: {
  username: string;
  email: string;
  password: string;
  role: string;
  employee_id?: string;
}): Promise<AppUserData> => {
  const res = await apiClient.post<AppUserData>('/users', data);
  return res.data;
};

export const updateUserRole = async (userId: number, role: string): Promise<AppUserData> => {
  const res = await apiClient.patch<AppUserData>(`/users/${userId}/role`, { role });
  return res.data;
};

export const updateUserStatus = async (userId: number, isActive: boolean): Promise<AppUserData> => {
  const res = await apiClient.patch<AppUserData>(`/users/${userId}/status`, { is_active: isActive });
  return res.data;
};

export const deleteUser = async (userId: number): Promise<void> => {
  await apiClient.delete(`/users/${userId}`);
};

