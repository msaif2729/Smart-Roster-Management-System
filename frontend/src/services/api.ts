import axios, { AxiosError, AxiosResponse } from 'axios';
import {
  API_BASE_URL,
  AUTH_TOKEN_STORAGE_KEY,
  ROSTER_GENERATION_TIMEOUT_MS,
  apiClient,
  clearStoredAuthToken,
  getStoredAuthToken,
  setStoredAuthToken,
} from '../api/client';
import type {
  ApiDetailObject,
  CoverageImpactItem,
  NormalizedApiError,
  PydanticValidationErrorItem,
  RosterValidationViolation,
  ValidationIssue,
} from '../types/roster';

export {
  API_BASE_URL,
  AUTH_TOKEN_STORAGE_KEY,
  ROSTER_GENERATION_TIMEOUT_MS,
  apiClient,
  clearStoredAuthToken,
  getStoredAuthToken,
  setStoredAuthToken,
};

const DEFAULT_STATUS_MESSAGES: Record<number, { code: string; message: string }> = {
  400: { code: 'BAD_REQUEST', message: 'The request was malformed or rejected by the server.' },
  401: { code: 'UNAUTHORIZED', message: 'Authentication required or session expired. Please log in again.' },
  403: { code: 'FORBIDDEN', message: 'You do not have permission to perform this action.' },
  404: { code: 'NOT_FOUND', message: 'The requested roster resource was not found.' },
  409: { code: 'CONFLICT', message: 'This action conflicts with the current roster lifecycle state.' },
  422: { code: 'VALIDATION_ERROR', message: 'Validation or scheduling constraints failed.' },
  500: { code: 'INTERNAL_SERVER_ERROR', message: 'An unexpected backend server error occurred.' },
};

export class RosterApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly isNetworkError: boolean;
  public readonly isTimeout: boolean;
  public readonly rosterRunId?: number;
  public readonly obligationId?: number;
  public readonly blockers: string[];
  public readonly violations: RosterValidationViolation[];
  public readonly validationErrors: ValidationIssue[];
  public readonly coverageImpact: CoverageImpactItem[];
  public readonly rawDetail?: NormalizedApiError['rawDetail'];
  public readonly response?: AxiosResponse;

  constructor(normalized: NormalizedApiError, response?: AxiosResponse) {
    super(normalized.message);
    this.name = 'RosterApiError';
    this.status = normalized.status;
    this.code = normalized.code;
    this.isNetworkError = normalized.isNetworkError;
    this.isTimeout = normalized.isTimeout;
    this.rosterRunId = normalized.rosterRunId;
    this.obligationId = normalized.obligationId;
    this.blockers = normalized.blockers;
    this.violations = normalized.violations;
    this.validationErrors = normalized.validationErrors;
    this.coverageImpact = normalized.coverageImpact;
    this.rawDetail = normalized.rawDetail;
    this.response = response;
  }
}

export function parseApiError(error: unknown): NormalizedApiError {
  if (error instanceof RosterApiError) {
    return {
      status: error.status,
      code: error.code,
      message: error.message,
      isNetworkError: error.isNetworkError,
      isTimeout: error.isTimeout,
      rosterRunId: error.rosterRunId,
      obligationId: error.obligationId,
      blockers: error.blockers,
      violations: error.violations,
      validationErrors: error.validationErrors,
      coverageImpact: error.coverageImpact,
      rawDetail: error.rawDetail,
    };
  }

  if (axios.isAxiosError(error)) {
    const axiosErr = error as AxiosError<{ detail?: NormalizedApiError['rawDetail'] }>;
    const isTimeout =
      axiosErr.code === 'ECONNABORTED' ||
      axiosErr.code === 'ETIMEDOUT' ||
      axiosErr.message.toLowerCase().includes('timeout');

    if (!axiosErr.response) {
      return {
        status: 0,
        code: isTimeout ? 'REQUEST_TIMEOUT' : 'NETWORK_ERROR',
        message: isTimeout
          ? 'The request timed out before the server finished responding.'
          : `Network error connecting to backend (${axiosErr.message || 'unreachable'}).`,
        isNetworkError: true,
        isTimeout,
        blockers: [],
        violations: [],
        validationErrors: [],
        coverageImpact: [],
        rawDetail: null,
      };
    }

    const status = axiosErr.response.status;
    const defaults = DEFAULT_STATUS_MESSAGES[status] || {
      code: `HTTP_${status}`,
      message: `Backend returned HTTP ${status}.`,
    };
    const detail = axiosErr.response.data?.detail ?? null;

    if (typeof detail === 'string') {
      return {
        status,
        code: defaults.code,
        message: detail || defaults.message,
        isNetworkError: false,
        isTimeout: false,
        blockers: [],
        violations: [],
        validationErrors: [],
        coverageImpact: [],
        rawDetail: detail,
      };
    }

    if (Array.isArray(detail)) {
      const items = detail as PydanticValidationErrorItem[];
      const combined = items
        .map((it) => {
          const path = Array.isArray(it.loc) ? it.loc.slice(1).join('.') : '';
          return path ? `${path}: ${it.msg}` : it.msg;
        })
        .filter(Boolean);
      return {
        status,
        code: defaults.code,
        message: combined.length > 0 ? combined.join('; ') : defaults.message,
        isNetworkError: false,
        isTimeout: false,
        blockers: combined,
        violations: [],
        validationErrors: [],
        coverageImpact: [],
        rawDetail: items,
      };
    }

    if (detail && typeof detail === 'object') {
      const obj = detail as ApiDetailObject;
      return {
        status,
        code: obj.code || defaults.code,
        message: obj.message || defaults.message,
        isNetworkError: false,
        isTimeout: false,
        rosterRunId: obj.roster_run_id,
        obligationId: obj.obligation_id,
        blockers: Array.isArray(obj.blockers) ? obj.blockers : [],
        violations: Array.isArray(obj.violations) ? obj.violations : [],
        validationErrors: Array.isArray(obj.errors) ? obj.errors : [],
        coverageImpact: Array.isArray(obj.coverage_impact) ? obj.coverage_impact : [],
        rawDetail: obj,
      };
    }

    return {
      status,
      code: defaults.code,
      message: defaults.message,
      isNetworkError: false,
      isTimeout: false,
      blockers: [],
      violations: [],
      validationErrors: [],
      coverageImpact: [],
      rawDetail: detail,
    };
  }

  const fallbackMsg = error instanceof Error ? error.message : 'Unexpected unknown error occurred.';
  return {
    status: 0,
    code: 'UNKNOWN_ERROR',
    message: fallbackMsg,
    isNetworkError: false,
    isTimeout: false,
    blockers: [],
    violations: [],
    validationErrors: [],
    coverageImpact: [],
    rawDetail: null,
  };
}

export function formatApiErrorMessage(err: unknown): string {
  const parsed = parseApiError(err);
  const extras: string[] = [];
  if (parsed.blockers.length > 0) {
    extras.push(...parsed.blockers);
  }
  if (parsed.violations.length > 0) {
    extras.push(...parsed.violations.map((v) => v.message));
  }
  if (parsed.validationErrors.length > 0) {
    extras.push(...parsed.validationErrors.map((v) => v.message));
  }
  if (extras.length === 0) {
    return parsed.message;
  }
  return `${parsed.message} (${extras.join('; ')})`;
}

export async function executeApiRequest<T>(operation: () => Promise<AxiosResponse<T>>): Promise<T> {
  try {
    const response = await operation();
    return response.data;
  } catch (error: unknown) {
    const response = axios.isAxiosError(error) ? error.response : undefined;
    throw new RosterApiError(parseApiError(error), response);
  }
}
