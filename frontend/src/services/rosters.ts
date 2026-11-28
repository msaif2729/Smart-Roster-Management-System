import { ROSTER_GENERATION_TIMEOUT_MS, apiClient, executeApiRequest } from './api';
import type {
  RosterGenerationRequest,
  RosterGenerationResponse,
  RosterOverrideResponse,
  RosterOverridesRequest,
  RosterRunDetailResponse,
  RosterRunListParams,
  RosterRunListResponse,
} from '../types/roster';

/**
 * Execute Module 3 CP-SAT roster generation + independent validation + DB persistence.
 * Uses an extended timeout sized safely for solver execution.
 */
export async function generateRoster(
  payload: RosterGenerationRequest
): Promise<RosterGenerationResponse> {
  const solverSeconds = payload.max_time_in_seconds ?? 60;
  const timeoutMs = Math.max(ROSTER_GENERATION_TIMEOUT_MS, (solverSeconds + 60) * 1000);
  return executeApiRequest<RosterGenerationResponse>(() =>
    apiClient.post<RosterGenerationResponse>('/rosters/generate', payload, {
      timeout: timeoutMs,
    })
  );
}

/**
 * List persisted roster runs with optional year, month, mode, status, and pagination filters.
 */
export async function listRosterRuns(params?: RosterRunListParams): Promise<RosterRunListResponse> {
  return executeApiRequest<RosterRunListResponse>(() =>
    apiClient.get<RosterRunListResponse>('/rosters/runs', { params })
  );
}

/**
 * Retrieve complete persisted schedule, assignments (with preserved roles),
 * coverage, workloads, weekly-off ledgers, replacement obligations, and conflicts.
 */
export async function getRosterRunDetail(rosterRunId: number): Promise<RosterRunDetailResponse> {
  return executeApiRequest<RosterRunDetailResponse>(() =>
    apiClient.get<RosterRunDetailResponse>(`/rosters/runs/${rosterRunId}`)
  );
}

/**
 * Apply manual roster overrides (DAY_STATUS / SHIFT / ASSIGNMENT) with full Step 6
 * independent re-validation, atomic persistence, and audit logging.
 */
export async function applyRosterOverrides(
  rosterRunId: number,
  payload: RosterOverridesRequest
): Promise<RosterOverrideResponse> {
  return executeApiRequest<RosterOverrideResponse>(() =>
    apiClient.put<RosterOverrideResponse>(`/rosters/runs/${rosterRunId}/overrides`, payload)
  );
}
