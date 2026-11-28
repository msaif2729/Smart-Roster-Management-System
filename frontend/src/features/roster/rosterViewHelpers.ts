import type { Shift as ShiftCatalogItem } from '../../api/scheduling';
import type {
  AssignmentRole,
  DayScheduleStatus,
  EmployeeWorkloadSummary,
  EmployeeWeeklyOffLedger,
  MappedCoverageResult,
  PersistedDaySchedule,
  PersistedRosterAssignment,
  RosterRunDetailResponse,
} from '../../types/roster';

export interface DateColumnMeta {
  isoDate: string;
  dayNumber: number;
  weekdayShort: string;
  isoWeekday: number; // 1=Mon .. 7=Sun
  isWeekend: boolean;
}

export interface EmployeeRosterRow {
  employeeId: string;
  employeeCode: string;
  fullName: string;
  podId: string | null;
  podCode: string | null;
  podName: string | null;
  workload: EmployeeWorkloadSummary | null;
  ledger: EmployeeWeeklyOffLedger | null;
  schedulesByDate: Record<string, PersistedDaySchedule>;
  assignmentsByDate: Record<string, PersistedRosterAssignment[]>;
  rolesUsed: AssignmentRole[];
  hasAnyAssignment: boolean;
}

export interface CoverageAggregateStats {
  totalOperatingSlots: number;
  metSlots: number;
  understaffedSlots: number;
  overstaffedSlots: number;
  closedSlots: number;
  totalShortageHeadcount: number;
  totalOverstaffedHeadcount: number;
}

const WEEKDAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

export const DAY_STATUS_STYLES: Record<
  DayScheduleStatus | string,
  { label: string; shortLabel: string; cellBg: string; badgeClass: string; borderClass: string }
> = {
  WORK: {
    label: 'Work Shift',
    shortLabel: 'WORK',
    cellBg: 'bg-white',
    badgeClass: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    borderClass: 'border-slate-200',
  },
  WEEKLY_OFF: {
    label: 'Weekly Off',
    shortLabel: 'W-OFF',
    cellBg: 'bg-sky-50/70',
    badgeClass: 'bg-sky-100 text-sky-800 border-sky-200',
    borderClass: 'border-sky-200/80',
  },
  HOLIDAY: {
    label: 'Public Holiday',
    shortLabel: 'HOL',
    cellBg: 'bg-purple-50/70',
    badgeClass: 'bg-purple-100 text-purple-800 border-purple-200',
    borderClass: 'border-purple-200/80',
  },
  LEAVE: {
    label: 'Approved Leave',
    shortLabel: 'LEAVE',
    cellBg: 'bg-amber-50/80',
    badgeClass: 'bg-amber-100 text-amber-800 border-amber-200',
    borderClass: 'border-amber-200/80',
  },
  COMP_OFF: {
    label: 'Comp-Off',
    shortLabel: 'COMP',
    cellBg: 'bg-indigo-50/70',
    badgeClass: 'bg-indigo-100 text-indigo-800 border-indigo-200',
    borderClass: 'border-indigo-200/80',
  },
  UNAVAILABLE: {
    label: 'Unavailable',
    shortLabel: 'UNAV',
    cellBg: 'bg-rose-50/70',
    badgeClass: 'bg-rose-100 text-rose-800 border-rose-200',
    borderClass: 'border-rose-200/80',
  },
  UNSCHEDULED: {
    label: 'Unscheduled',
    shortLabel: 'NONE',
    cellBg: 'bg-slate-50/90',
    badgeClass: 'bg-slate-100 text-slate-600 border-slate-200',
    borderClass: 'border-slate-200',
  },
};

export const ROLE_BADGE_STYLES: Record<
  string,
  { label: string; shortCode: string; badgeClass: string }
> = {
  PRIMARY: {
    label: 'PRIMARY',
    shortCode: 'PRI',
    badgeClass: 'bg-teal-100 text-teal-800 border-teal-200',
  },
  BACKUP: {
    label: 'BACKUP',
    shortCode: 'BKP',
    badgeClass: 'bg-amber-100 text-amber-800 border-amber-200',
  },
  TEMPORARY: {
    label: 'TEMPORARY',
    shortCode: 'TMP',
    badgeClass: 'bg-violet-100 text-violet-800 border-violet-200',
  },
};

export const RUN_STATUS_STYLES: Record<string, string> = {
  OPTIMAL: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  FEASIBLE: 'bg-teal-100 text-teal-800 border-teal-200',
  PUBLISHED: 'bg-blue-100 text-blue-800 border-blue-200',
  SUPERSEDED: 'bg-slate-200 text-slate-700 border-slate-300',
  INFEASIBLE: 'bg-red-100 text-red-800 border-red-200',
  FAILED: 'bg-red-100 text-red-800 border-red-200',
  DRAFT: 'bg-slate-100 text-slate-700 border-slate-200',
  GENERATING: 'bg-amber-100 text-amber-800 border-amber-200',
};

export function getAssignmentDisplayRole(asg: PersistedRosterAssignment): AssignmentRole {
  const candidate = asg.assignment_role || asg.role_label;
  if (candidate === 'BACKUP' || candidate === 'TEMPORARY' || candidate === 'PRIMARY') {
    return candidate;
  }
  return asg.is_backup ? 'BACKUP' : 'PRIMARY';
}

export function formatTimeShort(hhmmss?: string | null): string {
  if (!hhmmss) return '';
  return hhmmss.slice(0, 5);
}

export function formatShiftTimeWindow(shift?: ShiftCatalogItem | null): string | null {
  if (!shift) return null;
  const start = formatTimeShort(shift.start_time);
  const end = formatTimeShort(shift.end_time);
  if (!start || !end) return null;
  return `${start}–${end}`;
}

export function buildDateColumns(startDateIso: string, endDateIso: string): DateColumnMeta[] {
  const cols: DateColumnMeta[] = [];
  if (!startDateIso || !endDateIso) return cols;

  const [sy, sm, sd] = startDateIso.split('-').map(Number);
  const [ey, em, ed] = endDateIso.split('-').map(Number);
  const cur = new Date(Date.UTC(sy, sm - 1, sd));
  const end = new Date(Date.UTC(ey, em - 1, ed));

  while (cur <= end) {
    const y = cur.getUTCFullYear();
    const m = String(cur.getUTCMonth() + 1).padStart(2, '0');
    const d = String(cur.getUTCDate()).padStart(2, '0');
    const jsDay = cur.getUTCDay();
    const isoWeekday = jsDay === 0 ? 7 : jsDay;
    cols.push({
      isoDate: `${y}-${m}-${d}`,
      dayNumber: cur.getUTCDate(),
      weekdayShort: WEEKDAY_NAMES[jsDay],
      isoWeekday,
      isWeekend: isoWeekday >= 6,
    });
    cur.setUTCDate(cur.getUTCDate() + 1);
  }
  return cols;
}

export interface RosterRowFilterOptions {
  podId?: string;
  brandId?: string;
  processId?: string;
  employeeId?: string;
  roleFilter?: 'ALL' | AssignmentRole | 'UNASSIGNED';
  searchQuery?: string;
  onlyMatchingScopeEmployees?: boolean;
}

export function buildEmployeeRosterRows(
  detail: RosterRunDetailResponse,
  options: RosterRowFilterOptions = {}
): EmployeeRosterRow[] {
  const empMap = new Map<string, EmployeeRosterRow>();

  for (const ds of detail.day_schedules) {
    let row = empMap.get(ds.employee_id);
    if (!row) {
      row = {
        employeeId: ds.employee_id,
        employeeCode: ds.employee_code,
        fullName: ds.full_name,
        podId: ds.pod_id ?? null,
        podCode: ds.pod_code ?? null,
        podName: ds.pod_name ?? null,
        workload: detail.employee_workloads[ds.employee_id] ?? null,
        ledger: detail.weekly_off_ledgers[ds.employee_id] ?? null,
        schedulesByDate: {},
        assignmentsByDate: {},
        rolesUsed: [],
        hasAnyAssignment: false,
      };
      empMap.set(ds.employee_id, row);
    }
    row.schedulesByDate[ds.work_date] = ds;
  }

  for (const asg of detail.assignments) {
    if (options.brandId && asg.brand_id !== options.brandId) continue;
    if (options.processId && asg.process_id !== options.processId) continue;

    let row = empMap.get(asg.employee_id);
    if (!row) {
      row = {
        employeeId: asg.employee_id,
        employeeCode: asg.employee_code,
        fullName: asg.full_name,
        podId: asg.pod_id ?? null,
        podCode: asg.pod_code ?? null,
        podName: asg.pod_name ?? null,
        workload: detail.employee_workloads[asg.employee_id] ?? null,
        ledger: detail.weekly_off_ledgers[asg.employee_id] ?? null,
        schedulesByDate: {},
        assignmentsByDate: {},
        rolesUsed: [],
        hasAnyAssignment: false,
      };
      empMap.set(asg.employee_id, row);
    }

    if (!row.assignmentsByDate[asg.work_date]) {
      row.assignmentsByDate[asg.work_date] = [];
    }
    row.assignmentsByDate[asg.work_date].push(asg);
    row.hasAnyAssignment = true;

    const effRole = getAssignmentDisplayRole(asg);
    if (!row.rolesUsed.includes(effRole)) {
      row.rolesUsed.push(effRole);
    }
  }

  // Fallback for runs with workloads even if day_schedules were empty
  for (const [empId, wl] of Object.entries(detail.employee_workloads)) {
    if (!empMap.has(empId)) {
      empMap.set(empId, {
        employeeId: empId,
        employeeCode: wl.employee_code,
        fullName: wl.full_name,
        podId: wl.pod_id ?? null,
        podCode: null,
        podName: null,
        workload: wl,
        ledger: detail.weekly_off_ledgers[empId] ?? null,
        schedulesByDate: {},
        assignmentsByDate: {},
        rolesUsed: [],
        hasAnyAssignment: false,
      });
    }
  }

  const q = (options.searchQuery || '').trim().toLowerCase();

  return Array.from(empMap.values())
    .filter((row) => {
      if (options.podId && row.podId !== options.podId) return false;
      if (options.employeeId && row.employeeId !== options.employeeId) return false;
      if (options.onlyMatchingScopeEmployees && (options.brandId || options.processId)) {
        if (!row.hasAnyAssignment) return false;
      }
      if (options.roleFilter && options.roleFilter !== 'ALL') {
        if (options.roleFilter === 'UNASSIGNED') {
          if (row.hasAnyAssignment) return false;
        } else if (!row.rolesUsed.includes(options.roleFilter)) {
          return false;
        }
      }
      if (q) {
        const baseMatch =
          row.employeeId.toLowerCase().includes(q) ||
          row.employeeCode.toLowerCase().includes(q) ||
          row.fullName.toLowerCase().includes(q) ||
          (row.podName || '').toLowerCase().includes(q) ||
          (row.podCode || '').toLowerCase().includes(q);
        const asgMatch = Object.values(row.assignmentsByDate)
          .flat()
          .some(
            (a) =>
              a.brand_name.toLowerCase().includes(q) ||
              a.brand_code.toLowerCase().includes(q) ||
              a.process_name.toLowerCase().includes(q) ||
              a.process_code.toLowerCase().includes(q)
          );
        if (!baseMatch && !asgMatch) return false;
      }
      return true;
    })
    .sort((a, b) => a.employeeCode.localeCompare(b.employeeCode));
}

export function computeCoverageStats(coverageRows: MappedCoverageResult[]): CoverageAggregateStats {
  let totalOperatingSlots = 0;
  let metSlots = 0;
  let understaffedSlots = 0;
  let overstaffedSlots = 0;
  let closedSlots = 0;
  let totalShortageHeadcount = 0;
  let totalOverstaffedHeadcount = 0;

  for (const slot of coverageRows) {
    if (!slot.is_operating) {
      closedSlots += 1;
      continue;
    }
    totalOperatingSlots += 1;
    if (slot.coverage_status === 'MET') metSlots += 1;
    else if (slot.coverage_status === 'UNDERSTAFFED') understaffedSlots += 1;
    else if (slot.coverage_status === 'OVERSTAFFED') overstaffedSlots += 1;
    totalShortageHeadcount += slot.shortage_headcount;
    totalOverstaffedHeadcount += slot.overstaffed_headcount;
  }

  return {
    totalOperatingSlots,
    metSlots,
    understaffedSlots,
    overstaffedSlots,
    closedSlots,
    totalShortageHeadcount,
    totalOverstaffedHeadcount,
  };
}
