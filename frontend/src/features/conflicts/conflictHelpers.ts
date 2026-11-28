import type { Brand, Employee, Pod, Process } from '../../api/client';
import type {
  MappedCoverageResult,
  PersistedConflict,
  RosterRunDetailResponse,
} from '../../types/roster';

export interface EntityLookupMaps {
  employeesById: Record<string, Employee>;
  podsById: Record<string, Pod>;
  brandsById: Record<string, Brand>;
  processesById: Record<string, Process>;
}

export interface EnrichedConflict extends PersistedConflict {
  employeeCode: string | null;
  employeeName: string | null;
  podId: string | null;
  podCode: string | null;
  podName: string | null;
  brandCode: string | null;
  brandName: string | null;
  processCode: string | null;
  processName: string | null;
}

export interface ConflictMetricsSummary {
  totalConflicts: number;
  hardConstraintViolations: number;
  coverageShortageConflicts: number;
  employeeSchedulingConflicts: number;
  unresolvedConflicts: number;
  bySeverity: Record<string, number>;
  byCategory: Record<string, number>;
}

export interface ConflictFilterCriteria {
  category: string;
  severity: string;
  resolutionStatus: string;
  employeeId: string;
  podId: string;
  brandId: string;
  processId: string;
  conflictDate: string;
  searchQuery: string;
}

export interface CoverageGapMetrics {
  operatingSlotsCount: number;
  understaffedSlotsCount: number;
  overstaffedSlotsCount: number;
  metSlotsCount: number;
  closedSlotsCount: number;
  totalShortageHeadcount: number;
  totalRequiredMinOnShortageSlots: number;
  totalAssignedOnShortageSlots: number;
}

export interface BrandProcessShortageAggregate {
  key: string;
  brandId: string;
  brandLabel: string;
  processId: string;
  processLabel: string;
  affectedDatesCount: number;
  totalShortageHeadcount: number;
  totalRequiredMin: number;
  totalAssigned: number;
}

export const CATEGORY_LABELS: Record<string, { label: string; badgeClass: string }> = {
  HARD_CONSTRAINT_ERROR: {
    label: 'Hard Constraint',
    badgeClass: 'bg-red-100 text-red-800 border-red-200',
  },
  DIAGNOSTIC_SHORTAGE: {
    label: 'Coverage Shortage',
    badgeClass: 'bg-orange-100 text-orange-800 border-orange-200',
  },
  WARNING: {
    label: 'Warning',
    badgeClass: 'bg-amber-100 text-amber-800 border-amber-200',
  },
  PREFERENCE: {
    label: 'Preference',
    badgeClass: 'bg-blue-100 text-blue-800 border-blue-200',
  },
};

export const SEVERITY_BADGE_CLASS: Record<string, string> = {
  CRITICAL: 'bg-rose-100 text-rose-900 border-rose-300',
  ERROR: 'bg-red-100 text-red-800 border-red-200',
  WARNING: 'bg-amber-100 text-amber-800 border-amber-200',
  INFO: 'bg-sky-100 text-sky-800 border-sky-200',
};

export const RESOLUTION_STATUS_BADGE: Record<string, string> = {
  OPEN: 'bg-red-50 text-red-700 border-red-200',
  ACKNOWLEDGED: 'bg-amber-50 text-amber-800 border-amber-200',
  RESOLVED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  WAIVED: 'bg-slate-100 text-slate-600 border-slate-200',
};

export function enrichConflicts(
  detail: RosterRunDetailResponse,
  lookups: EntityLookupMaps
): EnrichedConflict[] {
  // Build run-level employee/pod, brand, and process metadata first, with master catalog fallback
  const empMeta = new Map<
    string,
    { code: string; name: string; podId: string | null; podCode: string | null; podName: string | null }
  >();
  for (const ds of detail.day_schedules) {
    if (!empMeta.has(ds.employee_id)) {
      empMeta.set(ds.employee_id, {
        code: ds.employee_code,
        name: ds.full_name,
        podId: ds.pod_id ?? null,
        podCode: ds.pod_code ?? null,
        podName: ds.pod_name ?? null,
      });
    }
  }
  for (const [eid, wl] of Object.entries(detail.employee_workloads)) {
    if (!empMeta.has(eid)) {
      const podObj = wl.pod_id ? lookups.podsById[wl.pod_id] : undefined;
      empMeta.set(eid, {
        code: wl.employee_code,
        name: wl.full_name,
        podId: wl.pod_id ?? null,
        podCode: podObj?.pod_code ?? null,
        podName: podObj?.pod_name ?? null,
      });
    }
  }

  const brandMeta = new Map<string, { code: string; name: string }>();
  const processMeta = new Map<string, { code: string; name: string }>();
  for (const cov of detail.coverage_results) {
    if (!brandMeta.has(cov.brand_id)) {
      brandMeta.set(cov.brand_id, { code: cov.brand_code, name: cov.brand_name });
    }
    if (!processMeta.has(cov.process_id)) {
      processMeta.set(cov.process_id, { code: cov.process_code, name: cov.process_name });
    }
  }

  return detail.conflicts.map((c) => {
    const eRun = c.employee_id ? empMeta.get(c.employee_id) : undefined;
    const eMaster = c.employee_id ? lookups.employeesById[c.employee_id] : undefined;
    const podId = eRun?.podId ?? eMaster?.pod_id ?? null;
    const podMaster = podId ? lookups.podsById[podId] : undefined;

    const bRun = c.brand_id ? brandMeta.get(c.brand_id) : undefined;
    const bMaster = c.brand_id ? lookups.brandsById[c.brand_id] : undefined;

    const pRun = c.process_id ? processMeta.get(c.process_id) : undefined;
    const pMaster = c.process_id ? lookups.processesById[c.process_id] : undefined;

    return {
      ...c,
      employeeCode: eRun?.code ?? eMaster?.employee_code ?? null,
      employeeName:
        eRun?.name ??
        (eMaster
          ? eMaster.full_name || `${eMaster.first_name} ${eMaster.last_name || ''}`.trim()
          : null),
      podId,
      podCode: eRun?.podCode ?? podMaster?.pod_code ?? null,
      podName: eRun?.podName ?? podMaster?.pod_name ?? eMaster?.pod_name ?? null,
      brandCode: bRun?.code ?? bMaster?.brand_code ?? null,
      brandName: bRun?.name ?? bMaster?.brand_name ?? null,
      processCode: pRun?.code ?? pMaster?.process_code ?? null,
      processName: pRun?.name ?? pMaster?.process_name ?? null,
    };
  });
}

export function computeConflictMetrics(conflicts: EnrichedConflict[]): ConflictMetricsSummary {
  const bySeverity: Record<string, number> = { CRITICAL: 0, ERROR: 0, WARNING: 0, INFO: 0 };
  const byCategory: Record<string, number> = {
    HARD_CONSTRAINT_ERROR: 0,
    DIAGNOSTIC_SHORTAGE: 0,
    WARNING: 0,
    PREFERENCE: 0,
  };

  let hardConstraintViolations = 0;
  let coverageShortageConflicts = 0;
  let employeeSchedulingConflicts = 0;
  let unresolvedConflicts = 0;

  for (const c of conflicts) {
    bySeverity[c.severity] = (bySeverity[c.severity] || 0) + 1;
    byCategory[c.conflict_category] = (byCategory[c.conflict_category] || 0) + 1;

    if (c.conflict_category === 'HARD_CONSTRAINT_ERROR') {
      hardConstraintViolations += 1;
    }
    if (
      c.conflict_category === 'DIAGNOSTIC_SHORTAGE' ||
      c.conflict_code === 'COVERAGE_UNDERSTAFFED'
    ) {
      coverageShortageConflicts += 1;
    }
    if (c.employee_id) {
      employeeSchedulingConflicts += 1;
    }
    if (c.resolution_status !== 'RESOLVED' && c.resolution_status !== 'WAIVED') {
      unresolvedConflicts += 1;
    }
  }

  return {
    totalConflicts: conflicts.length,
    hardConstraintViolations,
    coverageShortageConflicts,
    employeeSchedulingConflicts,
    unresolvedConflicts,
    bySeverity,
    byCategory,
  };
}

export function filterEnrichedConflicts(
  conflicts: EnrichedConflict[],
  criteria: ConflictFilterCriteria
): EnrichedConflict[] {
  const q = criteria.searchQuery.trim().toLowerCase();
  return conflicts.filter((c) => {
    if (criteria.category && c.conflict_category !== criteria.category) return false;
    if (criteria.severity && c.severity !== criteria.severity) return false;
    if (criteria.resolutionStatus && c.resolution_status !== criteria.resolutionStatus) return false;
    if (criteria.employeeId && c.employee_id !== criteria.employeeId) return false;
    if (criteria.podId && c.podId !== criteria.podId) return false;
    if (criteria.brandId && c.brand_id !== criteria.brandId) return false;
    if (criteria.processId && c.process_id !== criteria.processId) return false;
    if (criteria.conflictDate && c.conflict_date !== criteria.conflictDate) return false;
    if (q) {
      const hay = [
        String(c.conflict_id),
        c.conflict_code,
        c.message,
        c.employee_id,
        c.employeeCode,
        c.employeeName,
        c.podCode,
        c.podName,
        c.brand_id,
        c.brandCode,
        c.brandName,
        c.process_id,
        c.processCode,
        c.processName,
        c.conflict_date,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export function analyzeOperatingCoverageShortages(
  coverageResults: MappedCoverageResult[],
  filters?: { brandId?: string; processId?: string; workDate?: string }
): {
  metrics: CoverageGapMetrics;
  shortageSlots: MappedCoverageResult[];
  closedSlots: MappedCoverageResult[];
  byBrandProcess: BrandProcessShortageAggregate[];
} {
  let operatingSlotsCount = 0;
  let understaffedSlotsCount = 0;
  let overstaffedSlotsCount = 0;
  let metSlotsCount = 0;
  let closedSlotsCount = 0;
  let totalShortageHeadcount = 0;
  let totalRequiredMinOnShortageSlots = 0;
  let totalAssignedOnShortageSlots = 0;

  const shortageSlots: MappedCoverageResult[] = [];
  const closedSlots: MappedCoverageResult[] = [];
  const bpMap = new Map<string, BrandProcessShortageAggregate>();

  for (const slot of coverageResults) {
    if (filters?.brandId && slot.brand_id !== filters.brandId) continue;
    if (filters?.processId && slot.process_id !== filters.processId) continue;
    if (filters?.workDate && slot.work_date !== filters.workDate) continue;

    // Closed slots are NEVER counted as coverage shortages
    if (!slot.is_operating) {
      closedSlotsCount += 1;
      closedSlots.push(slot);
      continue;
    }

    operatingSlotsCount += 1;
    if (slot.coverage_status === 'UNDERSTAFFED' || slot.shortage_headcount > 0) {
      understaffedSlotsCount += 1;
      totalShortageHeadcount += slot.shortage_headcount;
      totalRequiredMinOnShortageSlots += slot.minimum_staff;
      totalAssignedOnShortageSlots += slot.assigned_staff;
      shortageSlots.push(slot);

      const key = `${slot.brand_id}::${slot.process_id}`;
      let agg = bpMap.get(key);
      if (!agg) {
        agg = {
          key,
          brandId: slot.brand_id,
          brandLabel: `${slot.brand_code} — ${slot.brand_name}`,
          processId: slot.process_id,
          processLabel: `${slot.process_code} — ${slot.process_name}`,
          affectedDatesCount: 0,
          totalShortageHeadcount: 0,
          totalRequiredMin: 0,
          totalAssigned: 0,
        };
        bpMap.set(key, agg);
      }
      agg.affectedDatesCount += 1;
      agg.totalShortageHeadcount += slot.shortage_headcount;
      agg.totalRequiredMin += slot.minimum_staff;
      agg.totalAssigned += slot.assigned_staff;
    } else if (slot.coverage_status === 'OVERSTAFFED') {
      overstaffedSlotsCount += 1;
    } else {
      metSlotsCount += 1;
    }
  }

  const byBrandProcess = Array.from(bpMap.values()).sort(
    (a, b) => b.totalShortageHeadcount - a.totalShortageHeadcount
  );

  return {
    metrics: {
      operatingSlotsCount,
      understaffedSlotsCount,
      overstaffedSlotsCount,
      metSlotsCount,
      closedSlotsCount,
      totalShortageHeadcount,
      totalRequiredMinOnShortageSlots,
      totalAssignedOnShortageSlots,
    },
    shortageSlots,
    closedSlots,
    byBrandProcess,
  };
}
