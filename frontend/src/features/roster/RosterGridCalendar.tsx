import React, { useMemo, useState } from 'react';
import {
  Search,
  Clock,
  AlertCircle,
  UserCheck,
  X,
  Calendar,
} from 'lucide-react';
import type { Shift as ShiftCatalogItem } from '../../api/scheduling';
import type {
  AssignmentRole,
  PersistedDaySchedule,
  PersistedRosterAssignment,
} from '../../types/roster';
import {
  DAY_STATUS_STYLES,
  ROLE_BADGE_STYLES,
  formatShiftTimeWindow,
  getAssignmentDisplayRole,
  type DateColumnMeta,
  type EmployeeRosterRow,
} from './rosterViewHelpers';

interface RosterGridCalendarProps {
  title: string;
  subtitle?: string;
  rows: EmployeeRosterRow[];
  dateColumns: DateColumnMeta[];
  shiftsById: Record<string, ShiftCatalogItem>;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  roleFilter: 'ALL' | AssignmentRole | 'UNASSIGNED';
  onRoleFilterChange: (role: 'ALL' | AssignmentRole | 'UNASSIGNED') => void;
  onSelectEmployeeView?: (employeeId: string) => void;
  emptyMessage?: string;
}

interface SelectedCellInfo {
  row: EmployeeRosterRow;
  date: string;
  schedule?: PersistedDaySchedule;
  assignments: PersistedRosterAssignment[];
}

export const RosterGridCalendar: React.FC<RosterGridCalendarProps> = ({
  title,
  subtitle,
  rows,
  dateColumns,
  shiftsById,
  searchQuery,
  onSearchChange,
  roleFilter,
  onRoleFilterChange,
  onSelectEmployeeView,
  emptyMessage = 'No employees or roster schedules match the current filters.',
}) => {
  const [pageSize, setPageSize] = useState<number>(15);
  const [page, setPage] = useState<number>(1);
  const [compactMode, setCompactMode] = useState<boolean>(false);
  const [selectedCell, setSelectedCell] = useState<SelectedCellInfo | null>(null);

  const totalPages = Math.max(1, Math.ceil(rows.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const visibleRows = useMemo(
    () => rows.slice((safePage - 1) * pageSize, safePage * pageSize),
    [rows, safePage, pageSize]
  );

  return (
    <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
      {/* Toolbar */}
      <div className="px-5 py-4 border-b border-slate-100 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
        <div>
          <h3 className="text-sm font-bold text-slate-900">{title}</h3>
          {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => {
                onSearchChange(e.target.value);
                setPage(1);
              }}
              placeholder="Search employee, brand, process..."
              aria-label="Search roster grid"
              className="pl-8 pr-3 py-1.5 text-xs border border-slate-200 rounded-lg bg-white text-slate-800 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-teal-500/30 w-56"
            />
          </div>

          <select
            value={roleFilter}
            onChange={(e) => {
              onRoleFilterChange(e.target.value as 'ALL' | AssignmentRole | 'UNASSIGNED');
              setPage(1);
            }}
            aria-label="Filter employees by assignment role"
            className="border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs font-medium bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-teal-500/30"
          >
            <option value="ALL">All Assignment Roles</option>
            <option value="PRIMARY">PRIMARY Only</option>
            <option value="BACKUP">BACKUP Only</option>
            <option value="TEMPORARY">TEMPORARY Only</option>
            <option value="UNASSIGNED">No Allocations</option>
          </select>

          <select
            value={pageSize}
            onChange={(e) => {
              setPageSize(Number(e.target.value));
              setPage(1);
            }}
            aria-label="Rows per page"
            className="border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs font-medium bg-white text-slate-700"
          >
            <option value={15}>15 rows / page</option>
            <option value={30}>30 rows / page</option>
            <option value={100}>All ({rows.length})</option>
          </select>

          <button
            type="button"
            onClick={() => setCompactMode((v) => !v)}
            className={`px-2.5 py-1.5 rounded-lg border text-xs font-medium cursor-pointer transition ${
              compactMode
                ? 'bg-slate-900 text-white border-slate-900'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
            }`}
          >
            {compactMode ? 'Compact Grid' : 'Detailed Grid'}
          </button>
        </div>
      </div>

      {/* Status & Role Legend */}
      <div className="px-5 py-2.5 bg-slate-50/70 border-b border-slate-100 flex flex-wrap items-center gap-3 text-[11px]">
        <span className="font-semibold text-slate-500 uppercase tracking-wider text-[10px]">
          Statuses:
        </span>
        {(['WORK', 'WEEKLY_OFF', 'HOLIDAY', 'LEAVE', 'COMP_OFF', 'UNAVAILABLE'] as const).map(
          (st) => (
            <span
              key={st}
              className={`px-2 py-0.5 rounded border font-medium ${DAY_STATUS_STYLES[st].badgeClass}`}
            >
              {DAY_STATUS_STYLES[st].shortLabel}
            </span>
          )
        )}
        <span className="text-slate-300">|</span>
        <span className="font-semibold text-slate-500 uppercase tracking-wider text-[10px]">
          Roles:
        </span>
        {(['PRIMARY', 'BACKUP', 'TEMPORARY'] as const).map((r) => (
          <span
            key={r}
            className={`px-2 py-0.5 rounded border font-semibold ${ROLE_BADGE_STYLES[r].badgeClass}`}
          >
            {r}
          </span>
        ))}
      </div>

      {/* Horizontal Scrollable Matrix Grid */}
      {visibleRows.length === 0 || dateColumns.length === 0 ? (
        <div className="px-6 py-12 text-center text-xs text-slate-500">{emptyMessage}</div>
      ) : (
        <div className="overflow-x-auto relative">
          <table className="border-collapse w-max min-w-full text-xs">
            <thead>
              <tr className="bg-slate-100/90 border-b border-slate-200 text-slate-700">
                <th className="sticky left-0 z-10 bg-slate-100 px-4 py-2.5 text-left font-bold border-r border-slate-200 min-w-[210px] shadow-[2px_0_4px_-2px_rgba(0,0,0,0.06)]">
                  Employee / Pod / Workload
                </th>
                {dateColumns.map((col) => (
                  <th
                    key={col.isoDate}
                    className={`px-2 py-2 text-center font-semibold border-r border-slate-200/80 ${
                      compactMode ? 'min-w-[82px]' : 'min-w-[132px]'
                    } ${col.isWeekend ? 'bg-slate-200/60 text-slate-800' : ''}`}
                  >
                    <div className="font-mono text-xs font-bold">{col.dayNumber}</div>
                    <div className="text-[10px] text-slate-500 uppercase">{col.weekdayShort}</div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {visibleRows.map((row) => (
                <tr key={row.employeeId} className="group hover:bg-slate-50/60">
                  {/* Sticky Employee Column */}
                  <td className="sticky left-0 z-10 bg-white group-hover:bg-slate-50 px-4 py-2.5 border-r border-slate-200 align-top shadow-[2px_0_4px_-2px_rgba(0,0,0,0.06)]">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-bold text-slate-900 leading-snug">{row.fullName}</div>
                        <div className="text-[10px] font-mono text-slate-500">
                          {row.employeeCode}
                          {row.podCode ? ` · ${row.podCode}` : ''}
                        </div>
                      </div>
                      {onSelectEmployeeView && (
                        <button
                          type="button"
                          onClick={() => onSelectEmployeeView(row.employeeId)}
                          title="Open Employee Calendar View"
                          className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-teal-50 text-teal-700 hover:bg-teal-100 cursor-pointer shrink-0"
                        >
                          Calendar
                        </button>
                      )}
                    </div>
                    {row.workload && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5 text-[10px] text-slate-600">
                        <span>W:{row.workload.work_days}d</span>
                        <span>O:{row.workload.weekly_off_days}d</span>
                        <span className="font-mono">
                          {row.workload.total_allocated_workload_hours}h
                        </span>
                      </div>
                    )}
                    {!row.hasAnyAssignment && (
                      <span className="mt-1 inline-block text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500 font-medium">
                        No assignments
                      </span>
                    )}
                  </td>

                  {/* Date Cells */}
                  {dateColumns.map((col) => {
                    const ds = row.schedulesByDate[col.isoDate];
                    const cellAsgs = row.assignmentsByDate[col.isoDate] || [];
                    const statusKey = ds?.status || 'UNSCHEDULED';
                    const stStyle = DAY_STATUS_STYLES[statusKey] || DAY_STATUS_STYLES.UNSCHEDULED;
                    const shiftObj = ds?.shift_id ? shiftsById[ds.shift_id] : undefined;
                    const shiftWindow = formatShiftTimeWindow(shiftObj);

                    return (
                      <td
                        key={col.isoDate}
                        onClick={() =>
                          setSelectedCell({
                            row,
                            date: col.isoDate,
                            schedule: ds,
                            assignments: cellAsgs,
                          })
                        }
                        className={`p-1.5 border-r border-slate-200/80 align-top cursor-pointer transition hover:ring-2 hover:ring-inset hover:ring-teal-500/50 ${
                          stStyle.cellBg
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1 mb-1">
                          <span
                            className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${stStyle.badgeClass}`}
                          >
                            {ds?.shift_code && statusKey === 'WORK'
                              ? ds.shift_code
                              : stStyle.shortLabel}
                          </span>
                          {ds?.has_conflict && (
                            <AlertCircle
                              className="w-3.5 h-3.5 text-red-500 shrink-0"
                              aria-label="Has conflict"
                            />
                          )}
                        </div>

                        {statusKey === 'WORK' && shiftWindow && !compactMode && (
                          <div className="flex items-center gap-1 text-[10px] text-slate-600 font-mono mb-1">
                            <Clock className="w-2.5 h-2.5 text-slate-400 shrink-0" />
                            <span>{shiftWindow}</span>
                          </div>
                        )}

                        {cellAsgs.length > 0 ? (
                          <div className="space-y-1">
                            {cellAsgs.map((asg, i) => {
                              const effRole = getAssignmentDisplayRole(asg);
                              const rStyle =
                                ROLE_BADGE_STYLES[effRole] || ROLE_BADGE_STYLES.PRIMARY;
                              return (
                                <div
                                  key={
                                    asg.roster_assignment_id ??
                                    `${asg.brand_id}-${asg.process_id}-${i}`
                                  }
                                  className="px-1.5 py-0.5 rounded bg-slate-50 border border-slate-200/90 text-[10px] leading-tight"
                                >
                                  <div className="flex items-center justify-between gap-1">
                                    <span className="font-semibold text-slate-800 truncate">
                                      {asg.brand_code}·{asg.process_code}
                                    </span>
                                    <span
                                      className={`px-1 rounded border text-[9px] font-bold shrink-0 ${rStyle.badgeClass}`}
                                    >
                                      {rStyle.shortCode}
                                    </span>
                                  </div>
                                  {!compactMode && (
                                    <div className="text-[9px] text-slate-500 font-mono">
                                      {asg.assigned_hours}h &middot; {effRole}
                                    </div>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        ) : statusKey === 'WORK' ? (
                          <div className="text-[10px] text-slate-400 italic">No brand split</div>
                        ) : null}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination Footer */}
      {totalPages > 1 && (
        <div className="px-5 py-3 border-t border-slate-100 bg-slate-50/60 flex items-center justify-between text-xs text-slate-600">
          <span>
            Showing {(safePage - 1) * pageSize + 1}–{Math.min(safePage * pageSize, rows.length)} of{' '}
            {rows.length} employees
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

      {/* Read-only Cell Inspector Panel */}
      {selectedCell && (
        <div className="border-t border-teal-200 bg-teal-50/40 px-5 py-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <Calendar className="w-4 h-4 text-teal-700" />
                <span className="text-sm font-bold text-slate-900">
                  {selectedCell.row.fullName} ({selectedCell.row.employeeCode})
                </span>
                <span className="text-xs font-mono px-2 py-0.5 rounded bg-white border border-slate-200 text-slate-700">
                  {selectedCell.date}
                </span>
                {selectedCell.schedule && (
                  <span
                    className={`text-xs font-bold px-2 py-0.5 rounded border ${
                      (DAY_STATUS_STYLES[selectedCell.schedule.status] ||
                        DAY_STATUS_STYLES.UNSCHEDULED
                      ).badgeClass
                    }`}
                  >
                    {selectedCell.schedule.status}
                  </span>
                )}
              </div>

              {selectedCell.schedule && selectedCell.schedule.status === 'WORK' && (
                <p className="text-xs text-slate-600 mt-1.5">
                  Shift:{' '}
                  <span className="font-semibold text-slate-800">
                    {selectedCell.schedule.shift_name || selectedCell.schedule.shift_id || '—'}
                  </span>
                  {selectedCell.schedule.shift_id && shiftsById[selectedCell.schedule.shift_id] && (
                    <span className="ml-1.5 font-mono text-slate-700">
                      ({formatShiftTimeWindow(shiftsById[selectedCell.schedule.shift_id])})
                    </span>
                  )}{' '}
                  &middot; Allocated:{' '}
                  <span className="font-mono font-semibold">
                    {selectedCell.schedule.assigned_hours}h
                  </span>{' '}
                  / Net:{' '}
                  <span className="font-mono">{selectedCell.schedule.shift_net_hours}h</span>{' '}
                  (Buffer:{' '}
                  <span className="font-mono">{selectedCell.schedule.buffer_hours}h</span>)
                </p>
              )}

              {selectedCell.assignments.length > 0 ? (
                <div className="mt-2.5 flex flex-wrap gap-2">
                  {selectedCell.assignments.map((asg, idx) => {
                    const effRole = getAssignmentDisplayRole(asg);
                    const rStyle = ROLE_BADGE_STYLES[effRole] || ROLE_BADGE_STYLES.PRIMARY;
                    return (
                      <div
                        key={asg.roster_assignment_id ?? idx}
                        className="px-3 py-1.5 rounded-xl bg-white border border-slate-200 text-xs flex items-center gap-2 shadow-2xs"
                      >
                        <UserCheck className="w-3.5 h-3.5 text-teal-600" />
                        <span className="font-semibold text-slate-900">
                          {asg.brand_name} / {asg.process_name}
                        </span>
                        <span className="font-mono text-slate-500">{asg.assigned_hours}h</span>
                        <span
                          className={`px-1.5 py-0.5 rounded border text-[10px] font-bold ${rStyle.badgeClass}`}
                        >
                          {effRole}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="text-xs text-slate-500 mt-1.5 italic">
                  No brand/process assignments on this date.
                </p>
              )}
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {onSelectEmployeeView && (
                <button
                  type="button"
                  onClick={() => onSelectEmployeeView(selectedCell.row.employeeId)}
                  className="px-3 py-1.5 rounded-lg bg-teal-600 text-white text-xs font-semibold hover:bg-teal-700 cursor-pointer"
                >
                  Open Employee View
                </button>
              )}
              <button
                type="button"
                onClick={() => setSelectedCell(null)}
                className="p-1.5 rounded-lg text-slate-500 hover:bg-white cursor-pointer"
                aria-label="Close cell details"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
