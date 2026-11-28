import { apiClient, executeApiRequest } from './api';
import type {
  PendingApprovalsListParams,
  PendingApprovalsListResponse,
  RosterApprovalHistoryResponse,
  RosterApprovalSummaryResponse,
  RosterApproveRequest,
  RosterPublishRequest,
  RosterPublishResponse,
  RosterRejectRequest,
  RosterSubmitApprovalRequest,
} from '../types/roster';

/**
 * Retrieve pending roster approval slots visible to the authenticated user.
 */
export async function listPendingApprovals(
  params?: PendingApprovalsListParams
): Promise<PendingApprovalsListResponse> {
  return executeApiRequest<PendingApprovalsListResponse>(() =>
    apiClient.get<PendingApprovalsListResponse>('/rosters/approvals/pending', { params })
  );
}

/**
 * Submit an eligible STRICT roster run for pod and manager approval.
 */
export async function submitRosterForApproval(
  rosterRunId: number,
  payload?: RosterSubmitApprovalRequest
): Promise<RosterApprovalSummaryResponse> {
  return executeApiRequest<RosterApprovalSummaryResponse>(() =>
    apiClient.post<RosterApprovalSummaryResponse>(
      `/rosters/runs/${rosterRunId}/approvals/submit`,
      payload ?? {}
    )
  );
}

/**
 * Retrieve approval status, publishing readiness, blockers, and optional roster details.
 */
export async function getRosterApprovals(
  rosterRunId: number,
  includeDetail = true
): Promise<RosterApprovalSummaryResponse> {
  return executeApiRequest<RosterApprovalSummaryResponse>(() =>
    apiClient.get<RosterApprovalSummaryResponse>(`/rosters/runs/${rosterRunId}/approvals`, {
      params: { include_detail: includeDetail },
    })
  );
}

/**
 * Retrieve chronological multi-round approval and publishing audit history for a run.
 */
export async function getRosterApprovalHistory(
  rosterRunId: number
): Promise<RosterApprovalHistoryResponse> {
  return executeApiRequest<RosterApprovalHistoryResponse>(() =>
    apiClient.get<RosterApprovalHistoryResponse>(`/rosters/runs/${rosterRunId}/approvals/history`)
  );
}

/**
 * Record an authorized POD_LEAD, OPERATIONS_MANAGER, or ADMIN approval.
 */
export async function approveRoster(
  rosterRunId: number,
  payload?: RosterApproveRequest
): Promise<RosterApprovalSummaryResponse> {
  return executeApiRequest<RosterApprovalSummaryResponse>(() =>
    apiClient.post<RosterApprovalSummaryResponse>(
      `/rosters/runs/${rosterRunId}/approvals/approve`,
      payload ?? {}
    )
  );
}

/**
 * Reject a submitted roster round with a mandatory reason.
 */
export async function rejectRoster(
  rosterRunId: number,
  payload: RosterRejectRequest
): Promise<RosterApprovalSummaryResponse> {
  return executeApiRequest<RosterApprovalSummaryResponse>(() =>
    apiClient.post<RosterApprovalSummaryResponse>(
      `/rosters/runs/${rosterRunId}/approvals/reject`,
      payload
    )
  );
}

/**
 * Independently re-validate, supersede any prior published run for the period,
 * and publish an approved STRICT roster atomically.
 */
export async function publishRoster(
  rosterRunId: number,
  payload?: RosterPublishRequest
): Promise<RosterPublishResponse> {
  return executeApiRequest<RosterPublishResponse>(() =>
    apiClient.post<RosterPublishResponse>(
      `/rosters/runs/${rosterRunId}/publish`,
      payload ?? {}
    )
  );
}
