import React, { useMemo } from 'react';
import { Clock, Calendar, Briefcase, CalendarOff, User } from 'lucide-react';
import type { Shift as ShiftCatalogItem } from '../../api/scheduling';
import type { RosterRunDetailResponse } from '../../types/roster';
import {
  DAY_STATUS_STYLES,
  ROLE_BADGE_STYLES,
  buildDateColumns,
  buildEmployeeRosterRows,
  formatShiftTimeWindow,
  getAssignmentDisplayRole,
} from './rosterViewHelpers';

interface EmployeeRosterCalendarViewProps {
  detail: RosterRunDetailResponse;
  shiftsById: Record<string, ShiftCatalogItem>;
  selectedEmployeeId: string;
  onSelectEmployee: (employeeId: string) => void;
}

const CALENDAR_HEADERS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export const EmployeeRosterCalendarView: React.FC<EmployeeRosterCalendarViewProps> = ({
  detail,
  shiftsById,
  selectedEmployeeId,
  onSelectEmployee,
}) => {
  const allRows = useMemo(() => buildEmployeeRosterRows(detail), [detail]);
  const selectedRow =
    allRows.find((r) => r.employeeId === selectedEmployeeId) || allRows[0] || null;
  const dateColumns = useMemo(
    () => buildDateColumns(detail.start_date, detail.end_date),
    [detail.start_date, detail.end_date]
  );

  // Leading blank slots so day 1 aligns with Monday-Sunday calendar columns
  const leadingPadCount = dateColumns.length > 0 ? dateColumns[0].isoWeekday - 1 : 0;

  // Weekly hours breakdown derived cleanly from day_schedules + weekly_off_ledgers
  const weeklySummaries = useMemo(() => {
    if (!selectedRow) return [];
    const ledger = selectedRow.ledger;
    if (ledger && ledger.weekly_breakdown.length > 0) {
      return ledger.weekly_breakdown.map((wb) => {
        let shiftNetHours = 0;
        let allocatedHours = 0;
        let workDays = 0;
        let offDays = 0;
        for (const d of wb.dates_in_month) {
          const ds = selectedRow.schedulesByDate[d];
          if (ds?.status === 'WORK') {
            workDays += 1;
            shiftNetHours += ds.shift_net_hours;
            allocatedHours += ds.assigned_hours;
          } else if (ds?.status === 'WEEKLY_OFF') {
            offDays += 1;
          }
        }
        return {
          key: `${wb.iso_year}-W${String(wb.iso_week).padStart(2, '0')}`,
          range: `${wb.dates_in_month[0]} .. ${wb.dates_in_month[wb.dates_in_month.length - 1]}`,
          workDays,
          offDays,
          requiredOffs: wb.required_offs_in_month,
          shiftNetHours: Number(shiftNetHours.toFixed(2)),
          allocatedHours: Number(allocatedHours.toFixed(2)),
          pendingReplacement: wb.pending_replacement_offs_count,
        };
      });
    }
    return [];
  }, [selectedRow]);

  const roleCounts = useMemo(() => {
    const counts = { PRIMARY: 0, BACKUP: 0, TEMPORARY: 0 };
    if (!selectedRow) return counts;
    for (const asg of Object.values(selectedRow.assignmentsByDate).flat()) {
      const r = getAssignmentDisplayRole(asg);
      counts[r] += 1;
    }
    return counts;
  }, [selectedRow]);

  if (!selectedRow) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-xs text-slate-500">
        No employee schedules are available in this roster run.
      </div>
    );
  }

  const wl = selectedRow.workload;

  return (
    <div className="space-y-5">
      {/* Selector & Employee Summary Strip */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs p-5">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-teal-50 text-teal-700 border border-teal-200 flex items-center justify-center">
              <User className="w-5 h-5" />
            </div>
            <div>
              <label
                htmlFor="employee-roster-selector"
                className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 block"
              >
                Selected Employee
              </label>
              <select
                id="employee-roster-selector"
                value={selectedRow.employeeId}
                onChange={(e) => onSelectEmployee(e.target.value)}
                className="mt-0.5 border border-slate-200 rounded-xl px-3 py-1.5 text-sm font-bold text-slate-900 bg-white focus:outline-none focus:ring-2 focus:ring-teal-500/30"
              >
                {allRows.map((r) => (
                  <option key={r.employeeId} value={r.employeeId}>
                    {r.employeeCode} — {r.fullName} {r.podCode ? `(${r.podCode})` : ''}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {wl && (
            <div className="flex flex-wrap gap-2 text-xs">
              <span className="px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200 font-semibold">
                Work: {wl.work_days}d
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-sky-50 text-sky-800 border border-sky-200 font-semibold">
                Weekly Off: {wl.weekly_off_days}d
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-purple-50 text-purple-800 border border-purple-200 font-semibold">
                Holiday: {wl.holiday_days}d
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-amber-50 text-amber-800 border border-amber-200 font-semibold">
                Leave: {wl.leave_days}d &middot; Comp-Off: {wl.comp_off_days}d
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-800 font-mono font-semibold">
                Workload: {wl.total_allocated_workload_hours}h / {wl.total_shift_net_hours}h shift
              </span>
            </div>
          )}
        </div>

        {/* Assignment Roles Summary */}
        <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center gap-3 text-xs">
          <span className="inline-flex items-center gap-1.5 text-slate-500 font-semibold">
            <Briefcase className="w-3.5 h-3.5" /> Role Breakdown:
          </span>
          <span className={`px-2 py-0.5 rounded border font-semibold ${ROLE_BADGE_STYLES.PRIMARY.badgeClass}`}>
            PRIMARY: {roleCounts.PRIMARY}
          </span>
          <span className={`px-2 py-0.5 rounded border font-semibold ${ROLE_BADGE_STYLES.BACKUP.badgeClass}`}>
            BACKUP: {roleCounts.BACKUP}
          </span>
          <span className={`px-2 py-0.5 rounded border font-semibold ${ROLE_BADGE_STYLES.TEMPORARY.badgeClass}`}>
            TEMPORARY: {roleCounts.TEMPORARY}
          </span>
          {selectedRow.ledger && (
            <span className="ml-auto inline-flex items-center gap-1 text-slate-600 font-mono text-[11px]">
              <CalendarOff className="w-3.5 h-3.5 text-sky-600" />
              Ledger carry-forward: {selectedRow.ledger.ending_fractional_balance_sevenths}/7
              {selectedRow.ledger.pending_replacement_offs_count > 0 &&
                ` (${selectedRow.ledger.pending_replacement_offs_count} pending replacement)`}
            </span>
          )}
        </div>
      </div>

      {/* Monthly 7-Column Calendar Grid */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Calendar className="w-4 h-4 text-teal-600" />
            <h3 className="text-sm font-bold text-slate-900">
              Monthly Schedule Calendar — {selectedRow.fullName}
            </h3>
          </div>
          <span className="text-xs font-mono text-slate-500">
            {detail.start_date} to {detail.end_date}
          </span>
        </div>

        <div className="p-4 overflow-x-auto">
          <div className="min-w-[780px] grid grid-cols-7 gap-2">
            {CALENDAR_HEADERS.map((h) => (
              <div
                key={h}
                className="text-center text-[11px] font-bold uppercase tracking-wider text-slate-500 pb-1"
              >
                {h}
              </div>
            ))}

            {Array.from({ length: leadingPadCount }).map((_, idx) => (
              <div
                key={`pad-${idx}`}
                className="min-h-[112px] rounded-xl bg-slate-50/50 border border-dashed border-slate-200/70"
              />
            ))}

            {dateColumns.map((col) => {
              const ds = selectedRow.schedulesByDate[col.isoDate];
              const dayAsgs = selectedRow.assignmentsByDate[col.isoDate] || [];
              const stKey = ds?.status || 'UNSCHEDULED';
              const stStyle = DAY_STATUS_STYLES[stKey] || DAY_STATUS_STYLES.UNSCHEDULED;
              const shiftObj = ds?.shift_id ? shiftsById[ds.shift_id] : undefined;
              const shiftWindow = formatShiftTimeWindow(shiftObj);

              return (
                <div
                  key={col.isoDate}
                  className={`min-h-[116px] rounded-xl border p-2.5 flex flex-col justify-between ${stStyle.cellBg} ${stStyle.borderClass}`}
                >
                  <div>
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-mono font-bold text-slate-900">
                        {col.dayNumber}
                      </span>
                      <span
                        className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${stStyle.badgeClass}`}
                      >
                        {stStyle.shortLabel}
                      </span>
                    </div>

                    {stKey === 'WORK' && ds && (
                      <div className="mt-1.5 text-[11px] text-slate-700">
                        <div className="font-semibold truncate">
                          {ds.shift_name || ds.shift_code || ds.shift_id}
                        </div>
                        {shiftWindow && (
                          <div className="flex items-center gap-1 text-[10px] font-mono text-slate-500">
                            <Clock className="w-2.5 h-2.5" />
                            <span>{shiftWindow}</span>
                          </div>
                        )}
                      </div>
                    )}

                    {dayAsgs.length > 0 && (
                      <div className="mt-2 space-y-1">
                        {dayAsgs.map((asg, i) => {
                          const effRole = getAssignmentDisplayRole(asg);
                          const rStyle =
                            ROLE_BADGE_STYLES[effRole] || ROLE_BADGE_STYLES.PRIMARY;
                          return (
                            <div
                              key={asg.roster_assignment_id ?? i}
                              className="px-1.5 py-1 rounded-lg bg-white border border-slate-200 text-[10px]"
                            >
                              <div className="font-semibold text-slate-900 truncate">
                                {asg.brand_name}
                              </div>
                              <div className="flex items-center justify-between gap-1 mt-0.5">
                                <span className="text-slate-600 truncate">{asg.process_code}</span>
                                <span
                                  className={`px-1 rounded border text-[9px] font-bold ${rStyle.badgeClass}`}
                                >
                                  {effRole}
                                </span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {ds && stKey === 'WORK' && (
                    <div className="mt-2 pt-1.5 border-t border-slate-200/70 flex items-center justify-between text-[10px] font-mono text-slate-500">
                      <span>Work {ds.assigned_hours}h</span>
                      <span>Buf {ds.buffer_hours}h</span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Weekly Workload Breakdown Table */}
      {weeklySummaries.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100">
            <h3 className="text-sm font-bold text-slate-900">Weekly Workload & Off Breakdown</h3>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                  <th className="py-2.5 px-4">ISO Week</th>
                  <th className="py-2.5 px-4">Dates in Period</th>
                  <th className="py-2.5 px-4">Work Days</th>
                  <th className="py-2.5 px-4">Weekly Offs (Actual / Req)</th>
                  <th className="py-2.5 px-4">Allocated Hours</th>
                  <th className="py-2.5 px-4">Shift Net Hours</th>
                  <th className="py-2.5 px-4">Pending Replacements</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {weeklySummaries.map((w) => (
                  <tr key={w.key} className="hover:bg-slate-50/70">
                    <td className="py-2.5 px-4 font-mono font-semibold text-slate-800">{w.key}</td>
                    <td className="py-2.5 px-4 font-mono text-slate-600">{w.range}</td>
                    <td className="py-2.5 px-4 font-mono">{w.workDays}</td>
                    <td className="py-2.5 px-4 font-mono">
                      {w.offDays} / {w.requiredOffs}
                    </td>
                    <td className="py-2.5 px-4 font-mono font-semibold text-slate-900">
                      {w.allocatedHours}h
                    </td>
                    <td className="py-2.5 px-4 font-mono text-slate-700">{w.shiftNetHours}h</td>
                    <td className="py-2.5 px-4 font-mono">{w.pendingReplacement}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
