import { apiClient, executeApiRequest } from './api';
import type {
  ReplacementOffItem,
  ReplacementOffListParams,
  ReplacementOffListResponse,
  ReplacementOffResolutionResponse,
  ReplacementOffSelectRequest,
} from '../types/roster';

/**
 * Retrieve replacement weekly-off obligations and live candidate dates for a roster run.
 */
export async function listReplacementOffs(
  rosterRunId: number,
  params?: ReplacementOffListParams
): Promise<ReplacementOffListResponse> {
  return executeApiRequest<ReplacementOffListResponse>(() =>
    apiClient.get<ReplacementOffListResponse>(
      `/rosters/runs/${rosterRunId}/replacement-offs`,
      { params }
    )
  );
}

/**
 * Retrieve a single replacement weekly-off obligation detail with candidate date feasibility.
 */
export async function getReplacementOffDetail(
  rosterRunId: number,
  obligationId: number
): Promise<ReplacementOffItem> {
  return executeApiRequest<ReplacementOffItem>(() =>
    apiClient.get<ReplacementOffItem>(
      `/rosters/runs/${rosterRunId}/replacement-offs/${obligationId}`
    )
  );
}

/**
 * Validate and assign a manager-selected replacement weekly-off date atomically.
 */
export async function selectReplacementOffDate(
  rosterRunId: number,
  obligationId: number,
  payload: ReplacementOffSelectRequest
): Promise<ReplacementOffResolutionResponse> {
  return executeApiRequest<ReplacementOffResolutionResponse>(() =>
    apiClient.post<ReplacementOffResolutionResponse>(
      `/rosters/runs/${rosterRunId}/replacement-offs/${obligationId}/select`,
      payload
    )
  );
}
