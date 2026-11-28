import React, { useMemo, useState } from 'react';
import { CheckCircle2, AlertTriangle, Users, Filter } from 'lucide-react';
import type { MappedCoverageResult } from '../../types/roster';
import { computeCoverageStats } from './rosterViewHelpers';

interface CoverageSummaryPanelProps {
  title?: string;
  subtitle?: string;
  coverageRows: MappedCoverageResult[];
  showBrandColumn?: boolean;
  showProcessColumn?: boolean;
}

const COVERAGE_BADGE_CLASS: Record<string, string> = {
  MET: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  UNDERSTAFFED: 'bg-red-50 text-red-700 border-red-200',
  OVERSTAFFED: 'bg-amber-50 text-amber-800 border-amber-200',
  CLOSED: 'bg-slate-100 text-slate-500 border-slate-200',
};

export const CoverageSummaryPanel: React.FC<CoverageSummaryPanelProps> = ({
  title = 'Daily Staffing & Coverage',
  subtitle,
  coverageRows,
  showBrandColumn = true,
  showProcessColumn = true,
}) => {
  const [statusFilter, setStatusFilter] = useState<'ALL_OPERATING' | 'GAPS_ONLY' | 'ALL'>('ALL_OPERATING');
  const [dateFilter, setDateFilter] = useState<string>('');
  const [page, setPage] = useState(1);
  const pageSize = 25;

  const stats = useMemo(() => computeCoverageStats(coverageRows), [coverageRows]);

  const filtered = useMemo(() => {
    return coverageRows.filter((row) => {
      if (statusFilter === 'ALL_OPERATING' && !row.is_operating) return false;
      if (
        statusFilter === 'GAPS_ONLY' &&
        row.coverage_status !== 'UNDERSTAFFED' &&
        row.coverage_status !== 'OVERSTAFFED'
      ) {
        return false;
      }
      if (dateFilter && row.work_date !== dateFilter) return false;
      return true;
    });
  }, [coverageRows, statusFilter, dateFilter]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pagedRows = filtered.slice((safePage - 1) * pageSize, safePage * pageSize);

  const uniqueDates = useMemo(
    () => Array.from(new Set(coverageRows.map((c) => c.work_date))).sort(),
    [coverageRows]
  );

  return (
    <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
      <div className="px-5 py-4 border-b border-slate-100 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
        <div>
          <h3 className="text-sm font-bold text-slate-900">{title}</h3>
          {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
          <div className="flex flex-wrap items-center gap-2 mt-2 text-xs">
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-semibold">
              <Users className="w-3.5 h-3.5 text-slate-500" />
              Operating: {stats.totalOperatingSlots}
            </span>
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 font-semibold">
              <CheckCircle2 className="w-3.5 h-3.5" />
              Met: {stats.metSlots}
            </span>
            <span
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border font-semibold ${
                stats.understaffedSlots > 0
                  ? 'bg-red-50 text-red-700 border-red-200'
                  : 'bg-slate-50 text-slate-600 border-slate-200'
              }`}
            >
              <AlertTriangle className="w-3.5 h-3.5" />
              Understaffed: {stats.understaffedSlots} (short {stats.totalShortageHeadcount})
            </span>
            {stats.overstaffedSlots > 0 && (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-50 text-amber-800 border border-amber-200 font-semibold">
                Overstaffed: {stats.overstaffedSlots} (+{stats.totalOverstaffedHeadcount})
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <Filter className="w-3.5 h-3.5" />
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value as 'ALL_OPERATING' | 'GAPS_ONLY' | 'ALL');
                setPage(1);
              }}
              aria-label="Filter coverage slots by status"
              className="border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs font-medium bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-teal-500/30"
            >
              <option value="ALL_OPERATING">Operating Slots</option>
              <option value="GAPS_ONLY">Coverage Gaps Only</option>
              <option value="ALL">All (incl. Closed)</option>
            </select>
          </div>

          <select
            value={dateFilter}
            onChange={(e) => {
              setDateFilter(e.target.value);
              setPage(1);
            }}
            aria-label="Filter coverage slots by date"
            className="border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs font-medium bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-teal-500/30"
          >
            <option value="">All Dates ({uniqueDates.length})</option>
            {uniqueDates.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </div>
      </div>

      {pagedRows.length === 0 ? (
        <div className="px-5 py-8 text-center text-xs text-slate-500">
          No coverage slots match the selected filter criteria.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                <th className="py-2.5 px-4">Date</th>
                {showBrandColumn && <th className="py-2.5 px-4">Brand</th>}
                {showProcessColumn && <th className="py-2.5 px-4">Process</th>}
                <th className="py-2.5 px-4">Required (Min–Max)</th>
                <th className="py-2.5 px-4">Actual</th>
                <th className="py-2.5 px-4">Gap / Delta</th>
                <th className="py-2.5 px-4">Status</th>
                <th className="py-2.5 px-4">Assigned Employees</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {pagedRows.map((slot) => {
                const badgeClass =
                  COVERAGE_BADGE_CLASS[slot.coverage_status] ||
                  'bg-slate-100 text-slate-700 border-slate-200';
                return (
                  <tr
                    key={`${slot.brand_id}-${slot.process_id}-${slot.work_date}`}
                    className="hover:bg-slate-50/80"
                  >
                    <td className="py-2.5 px-4 font-mono font-medium text-slate-800 whitespace-nowrap">
                      {slot.work_date}
                    </td>
                    {showBrandColumn && (
                      <td className="py-2.5 px-4 whitespace-nowrap">
                        <span className="font-semibold text-slate-800">{slot.brand_name}</span>
                        <span className="ml-1.5 text-[10px] text-slate-400 font-mono">
                          {slot.brand_code}
                        </span>
                      </td>
                    )}
                    {showProcessColumn && (
                      <td className="py-2.5 px-4 whitespace-nowrap">
                        <span className="font-medium text-slate-800">{slot.process_name}</span>
                        <span className="ml-1.5 text-[10px] text-slate-400 font-mono">
                          {slot.process_code}
                        </span>
                      </td>
                    )}
                    <td className="py-2.5 px-4 font-mono text-slate-700 whitespace-nowrap">
                      {slot.is_operating
                        ? `${slot.minimum_staff}–${slot.maximum_staff ?? '∞'} (${slot.required_hours_per_employee}h)`
                        : 'Closed'}
                    </td>
                    <td className="py-2.5 px-4 font-mono font-semibold text-slate-900">
                      {slot.assigned_staff}
                    </td>
                    <td className="py-2.5 px-4 font-mono whitespace-nowrap">
                      {slot.shortage_headcount > 0 ? (
                        <span className="text-red-600 font-semibold">
                          -{slot.shortage_headcount}
                        </span>
                      ) : slot.overstaffed_headcount > 0 ? (
                        <span className="text-amber-700 font-semibold">
                          +{slot.overstaffed_headcount}
                        </span>
                      ) : (
                        <span className="text-slate-400">0</span>
                      )}
                    </td>
                    <td className="py-2.5 px-4 whitespace-nowrap">
                      <span
                        className={`inline-block px-2 py-0.5 rounded-md border text-[10px] font-bold ${badgeClass}`}
                      >
                        {slot.coverage_status}
                      </span>
                    </td>
                    <td className="py-2.5 px-4">
                      {slot.assigned_employee_ids.length === 0 ? (
                        <span className="text-slate-400 italic">None</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {slot.assigned_employee_ids.map((eid) => (
                            <span
                              key={eid}
                              className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-mono text-[10px]"
                            >
                              {eid}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {totalPages > 1 && (
        <div className="px-5 py-3 border-t border-slate-100 bg-slate-50/60 flex items-center justify-between text-xs text-slate-600">
          <span>
            Showing {(safePage - 1) * pageSize + 1}–
            {Math.min(safePage * pageSize, filtered.length)} of {filtered.length} slots
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="px-2.5 py-1 rounded-lg border border-slate-200 bg-white disabled:opacity-40 cursor-pointer"
            >
              Prev
            </button>
            <span className="font-mono">
              {safePage}/{totalPages}
            </span>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="px-2.5 py-1 rounded-lg border border-slate-200 bg-white disabled:opacity-40 cursor-pointer"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
