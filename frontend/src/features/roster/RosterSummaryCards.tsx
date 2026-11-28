import React from 'react';
import {
  Users,
  Briefcase,
  CheckCircle2,
  AlertTriangle,
  CalendarOff,
  ShieldCheck,
} from 'lucide-react';
import type { RosterRunDetailResponse } from '../../types/roster';
import { RUN_STATUS_STYLES } from './rosterViewHelpers';

interface RosterSummaryCardsProps {
  detail: RosterRunDetailResponse;
}

export const RosterSummaryCards: React.FC<RosterSummaryCardsProps> = ({ detail }) => {
  const { summary } = detail;
  const assignedEmployeesCount = Object.values(detail.employee_workloads).filter(
    (w) => w.work_days > 0 || w.total_process_allocations > 0
  ).length;
  const weeklyOffDaysTotal =
    summary.status_counts['WEEKLY_OFF'] ??
    Object.values(detail.employee_workloads).reduce((acc, w) => acc + w.weekly_off_days, 0);

  const coveragePct =
    summary.operating_coverage_slots > 0
      ? Math.round((summary.coverage_met_slots / summary.operating_coverage_slots) * 100)
      : 100;

  const statusPillClass =
    RUN_STATUS_STYLES[detail.status] || 'bg-slate-100 text-slate-700 border-slate-200';

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
      {/* 1. Employees */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Employees
          </span>
          <div className="w-8 h-8 rounded-xl bg-teal-50 text-teal-600 flex items-center justify-center">
            <Users className="w-4 h-4" />
          </div>
        </div>
        <div className="text-2xl font-bold text-slate-900">{summary.num_employees}</div>
        <p className="text-xs text-slate-500 mt-1">
          <span className="font-semibold text-teal-700">{assignedEmployeesCount}</span> active
          working &middot; {summary.num_dates} days
        </p>
      </div>

      {/* 2. Assignments & Roles */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Allocations
          </span>
          <div className="w-8 h-8 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center">
            <Briefcase className="w-4 h-4" />
          </div>
        </div>
        <div className="text-2xl font-bold text-slate-900">{summary.total_assignments}</div>
        <div className="flex flex-wrap gap-1 mt-1.5 text-[10px] font-semibold">
          <span className="px-1.5 py-0.5 rounded bg-teal-50 text-teal-700 border border-teal-200">
            PRI {summary.primary_assignments}
          </span>
          <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
            BKP {summary.backup_assignments}
          </span>
          <span className="px-1.5 py-0.5 rounded bg-violet-50 text-violet-700 border border-violet-200">
            TMP {summary.temporary_assignments}
          </span>
        </div>
      </div>

      {/* 3. Coverage & Gaps */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Daily Coverage
          </span>
          <div
            className={`w-8 h-8 rounded-xl flex items-center justify-center ${
              summary.coverage_understaffed_slots > 0
                ? 'bg-red-50 text-red-600'
                : 'bg-emerald-50 text-emerald-600'
            }`}
          >
            <CheckCircle2 className="w-4 h-4" />
          </div>
        </div>
        <div className="text-2xl font-bold text-slate-900">
          {summary.coverage_met_slots}/{summary.operating_coverage_slots}
          <span className="text-xs font-semibold text-slate-500 ml-1.5">({coveragePct}%)</span>
        </div>
        <p className="text-xs text-slate-500 mt-1">
          Shortage:{' '}
          <span
            className={`font-semibold ${
              summary.total_shortage_headcount > 0 ? 'text-red-600' : 'text-emerald-700'
            }`}
          >
            {summary.total_shortage_headcount}
          </span>{' '}
          ({summary.coverage_understaffed_slots} slots)
        </p>
      </div>

      {/* 4. Conflicts */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Conflicts
          </span>
          <div
            className={`w-8 h-8 rounded-xl flex items-center justify-center ${
              summary.hard_error_count > 0 || summary.diagnostic_shortage_count > 0
                ? 'bg-amber-50 text-amber-600'
                : 'bg-emerald-50 text-emerald-600'
            }`}
          >
            <AlertTriangle className="w-4 h-4" />
          </div>
        </div>
        <div className="text-2xl font-bold text-slate-900">{summary.total_conflicts}</div>
        <p className="text-xs text-slate-500 mt-1">
          Hard {summary.hard_error_count} &middot; Gaps {summary.diagnostic_shortage_count} &middot;
          Warn {summary.warning_count}
        </p>
      </div>

      {/* 5. Weekly Offs & Replacement Queue */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Weekly Offs
          </span>
          <div className="w-8 h-8 rounded-xl bg-sky-50 text-sky-600 flex items-center justify-center">
            <CalendarOff className="w-4 h-4" />
          </div>
        </div>
        <div className="text-2xl font-bold text-slate-900">{weeklyOffDaysTotal}</div>
        <p className="text-xs text-slate-500 mt-1">
          Pending replacements:{' '}
          <span
            className={`font-semibold ${
              summary.pending_replacement_offs_count > 0 ? 'text-amber-700' : 'text-slate-700'
            }`}
          >
            {summary.pending_replacement_offs_count}
          </span>
        </p>
      </div>

      {/* 6. Run Status & Publishability */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Roster Status
          </span>
          <div className="w-8 h-8 rounded-xl bg-slate-100 text-slate-700 flex items-center justify-center">
            <ShieldCheck className="w-4 h-4" />
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <span
            className={`text-xs font-bold px-2.5 py-1 rounded-lg border ${statusPillClass}`}
          >
            {detail.status}
          </span>
          <span className="text-xs font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-700">
            {detail.mode}
          </span>
        </div>
        <p className="text-xs text-slate-500 mt-2 truncate" title={detail.publishability_reason}>
          {detail.is_publishable ? 'Publishable (Validated)' : `Val: ${detail.validation_status}`}
        </p>
      </div>
    </div>
  );
};
