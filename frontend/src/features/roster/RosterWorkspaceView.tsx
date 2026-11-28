import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  CalendarRange,
  RefreshCw,
  Building2,
  Layers,
  Activity,
  User,
  Users,
  AlertTriangle,
  Loader2,
  ChevronLeft,
  ChevronRight,
  Search,
} from 'lucide-react';
import {
  fetchBrands,
  fetchPods,
  fetchProcesses,
  type Brand,
  type Pod,
  type Process,
} from '../../api/client';
import { getShifts, type Shift as ShiftCatalogItem } from '../../api/scheduling';
import {
  MONTH_NAMES,
  usePlanningPeriod,
} from '../../context/PlanningPeriodContext';
import { formatApiErrorMessage } from '../../services/api';
import { getRosterRunDetail, listRosterRuns } from '../../services/rosters';
import type {
  AssignmentRole,
  RosterMode,
  RosterRunDetailResponse,
  RosterRunListItem,
  RosterRunStatus,
} from '../../types/roster';
import { CoverageSummaryPanel } from './CoverageSummaryPanel';
import { EmployeeRosterCalendarView } from './EmployeeRosterCalendarView';
import { RosterGridCalendar } from './RosterGridCalendar';
import { RosterSummaryCards } from './RosterSummaryCards';
import {
  RUN_STATUS_STYLES,
  buildDateColumns,
  buildEmployeeRosterRows,
} from './rosterViewHelpers';

type WorkspaceTab = 'COMPANY' | 'POD' | 'BRAND' | 'PROCESS' | 'EMPLOYEE';

const TAB_ITEMS: Array<{
  id: WorkspaceTab;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: 'COMPANY', label: 'Company-wide', icon: Users },
  { id: 'POD', label: 'Pod-wise', icon: Layers },
  { id: 'BRAND', label: 'Brand-wise', icon: Building2 },
  { id: 'PROCESS', label: 'Process-wise', icon: Activity },
  { id: 'EMPLOYEE', label: 'Employee-wise', icon: User },
];

export const RosterWorkspaceView: React.FC = () => {
  const { runId: routeRunIdParam } = useParams<{ runId?: string }>();
  const navigate = useNavigate();
  const { year, month, setPeriod, nextMonth, prevMonth } = usePlanningPeriod();

  // Filters & run selection
  const [filterByPeriod, setFilterByPeriod] = useState<boolean>(true);
  const [modeFilter, setModeFilter] = useState<'ALL' | RosterMode>('ALL');
  const [statusFilter, setStatusFilter] = useState<'ALL' | RosterRunStatus>('ALL');
  const [runSearch, setRunSearch] = useState<string>('');

  // Persisted runs list + active run detail
  const [runs, setRuns] = useState<RosterRunListItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(() => {
    const parsed = routeRunIdParam ? Number(routeRunIdParam) : NaN;
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  });
  const [runDetail, setRunDetail] = useState<RosterRunDetailResponse | null>(null);

  // Master catalogs loaded once for shift times & empty entity filter selectors
  const [podsCatalog, setPodsCatalog] = useState<Pod[]>([]);
  const [brandsCatalog, setBrandsCatalog] = useState<Brand[]>([]);
  const [processesCatalog, setProcessesCatalog] = useState<Process[]>([]);
  const [shiftsById, setShiftsById] = useState<Record<string, ShiftCatalogItem>>({});

  // Loading & error states
  const [loadingRuns, setLoadingRuns] = useState<boolean>(true);
  const [loadingDetail, setLoadingDetail] = useState<boolean>(false);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  // Workspace view tabs & view-specific selectors
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('COMPANY');
  const [gridSearch, setGridSearch] = useState<string>('');
  const [roleFilter, setRoleFilter] = useState<'ALL' | AssignmentRole | 'UNASSIGNED'>('ALL');
  const [selectedPodId, setSelectedPodId] = useState<string>('');
  const [selectedBrandId, setSelectedBrandId] = useState<string>('');
  const [selectedProcessId, setSelectedProcessId] = useState<string>('');
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<string>('');

  // Load master catalogs once (pods, brands, processes, shifts)
  useEffect(() => {
    let active = true;
    Promise.all([
      fetchPods().catch(() => []),
      fetchBrands({ limit: 100 }).then((r) => r.items).catch(() => []),
      fetchProcesses().catch(() => []),
      getShifts().catch(() => []),
    ]).then(([podsList, brandsList, procList, shiftsList]) => {
      if (!active) return;
      setPodsCatalog(podsList);
      setBrandsCatalog(brandsList);
      setProcessesCatalog(procList);
      const map: Record<string, ShiftCatalogItem> = {};
      for (const sh of shiftsList) {
        map[sh.shift_id] = sh;
      }
      setShiftsById(map);
    });
    return () => {
      active = false;
    };
  }, []);

  const isInitialRouteSyncRef = React.useRef(true);

  // Load persisted roster runs whenever filters change
  const loadRuns = useCallback(async () => {
    setLoadingRuns(true);
    setRunsError(null);
    try {
      const res = await listRosterRuns({
        year: filterByPeriod ? year : undefined,
        month: filterByPeriod ? month : undefined,
        mode: modeFilter === 'ALL' ? undefined : modeFilter,
        status: statusFilter === 'ALL' ? undefined : statusFilter,
        page: 1,
        page_size: 50,
      });
      setRuns(res.items);

      const parsedParam = routeRunIdParam ? Number(routeRunIdParam) : NaN;
      setSelectedRunId((prev) => {
        if (isInitialRouteSyncRef.current && Number.isFinite(parsedParam) && parsedParam > 0) {
          isInitialRouteSyncRef.current = false;
          return parsedParam;
        }
        isInitialRouteSyncRef.current = false;
        if (prev && res.items.some((i) => i.roster_run_id === prev)) return prev;
        return res.items[0]?.roster_run_id ?? null;
      });
    } catch (err) {
      setRunsError(formatApiErrorMessage(err));
      setRuns([]);
    } finally {
      setLoadingRuns(false);
    }
  }, [filterByPeriod, year, month, modeFilter, statusFilter, routeRunIdParam]);

  useEffect(() => {
    loadRuns();
  }, [loadRuns]);

  // Load selected roster run detail cleanly without duplicate requests
  const loadDetail = useCallback(async (rid: number) => {
    setLoadingDetail(true);
    setDetailError(null);
    try {
      const detail = await getRosterRunDetail(rid);
      setRunDetail(detail);
    } catch (err) {
      setDetailError(formatApiErrorMessage(err));
      setRunDetail(null);
    } finally {
      setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    if (selectedRunId !== null) {
      loadDetail(selectedRunId);
    } else {
      setRunDetail(null);
      setDetailError(null);
    }
  }, [selectedRunId, loadDetail]);

  const filteredRuns = useMemo(() => {
    const q = runSearch.trim().toLowerCase();
    if (!q) return runs;
    return runs.filter(
      (r) =>
        r.roster_name.toLowerCase().includes(q) ||
        String(r.roster_run_id).includes(q) ||
        r.status.toLowerCase().includes(q) ||
        r.mode.toLowerCase().includes(q)
    );
  }, [runs, runSearch]);

  // Derive available pods, brands, processes, employees from run detail + master catalogs
  const availablePods = useMemo(() => {
    const seen = new Map<string, { id: string; label: string }>();
    for (const p of podsCatalog) {
      seen.set(p.pod_id, { id: p.pod_id, label: `${p.pod_code} — ${p.pod_name}` });
    }
    if (runDetail) {
      for (const ds of runDetail.day_schedules) {
        if (ds.pod_id && !seen.has(ds.pod_id)) {
          seen.set(ds.pod_id, {
            id: ds.pod_id,
            label: ds.pod_name ? `${ds.pod_code || ds.pod_id} — ${ds.pod_name}` : ds.pod_id,
          });
        }
      }
    }
    return Array.from(seen.values());
  }, [podsCatalog, runDetail]);

  const availableBrands = useMemo(() => {
    const seen = new Map<string, { id: string; label: string }>();
    for (const b of brandsCatalog) {
      seen.set(b.brand_id, { id: b.brand_id, label: `${b.brand_code} — ${b.brand_name}` });
    }
    if (runDetail) {
      for (const c of runDetail.coverage_results) {
        if (!seen.has(c.brand_id)) {
          seen.set(c.brand_id, { id: c.brand_id, label: `${c.brand_code} — ${c.brand_name}` });
        }
      }
    }
    return Array.from(seen.values());
  }, [brandsCatalog, runDetail]);

  const availableProcesses = useMemo(() => {
    const seen = new Map<string, { id: string; label: string }>();
    for (const p of processesCatalog) {
      seen.set(p.process_id, {
        id: p.process_id,
        label: `${p.process_code} — ${p.process_name}`,
      });
    }
    if (runDetail) {
      for (const c of runDetail.coverage_results) {
        if (!seen.has(c.process_id)) {
          seen.set(c.process_id, {
            id: c.process_id,
            label: `${c.process_code} — ${c.process_name}`,
          });
        }
      }
    }
    return Array.from(seen.values());
  }, [processesCatalog, runDetail]);

  // Keep view selectors defaulted cleanly when detail loads
  useEffect(() => {
    if (!selectedPodId && availablePods.length > 0) setSelectedPodId(availablePods[0].id);
  }, [availablePods, selectedPodId]);

  useEffect(() => {
    if (!selectedBrandId && availableBrands.length > 0) setSelectedBrandId(availableBrands[0].id);
  }, [availableBrands, selectedBrandId]);

  useEffect(() => {
    if (!selectedProcessId && availableProcesses.length > 0) {
      setSelectedProcessId(availableProcesses[0].id);
    }
  }, [availableProcesses, selectedProcessId]);

  useEffect(() => {
    if (runDetail && !selectedEmployeeId && runDetail.day_schedules.length > 0) {
      setSelectedEmployeeId(runDetail.day_schedules[0].employee_id);
    }
  }, [runDetail, selectedEmployeeId]);

  const dateColumns = useMemo(
    () => (runDetail ? buildDateColumns(runDetail.start_date, runDetail.end_date) : []),
    [runDetail]
  );

  // View-specific derived rows & coverage
  const companyRows = useMemo(
    () =>
      runDetail
        ? buildEmployeeRosterRows(runDetail, { roleFilter, searchQuery: gridSearch })
        : [],
    [runDetail, roleFilter, gridSearch]
  );

  const podRows = useMemo(
    () =>
      runDetail
        ? buildEmployeeRosterRows(runDetail, {
            podId: selectedPodId || undefined,
            roleFilter,
            searchQuery: gridSearch,
          })
        : [],
    [runDetail, selectedPodId, roleFilter, gridSearch]
  );

  const podCoverageRows = useMemo(() => {
    if (!runDetail) return [];
    const podEmpSet = new Set(podRows.map((r) => r.employeeId));
    return runDetail.coverage_results.filter(
      (c) => c.assigned_employee_ids.some((id) => podEmpSet.has(id)) || c.shortage_headcount > 0
    );
  }, [runDetail, podRows]);

  const brandRows = useMemo(
    () =>
      runDetail
        ? buildEmployeeRosterRows(runDetail, {
            brandId: selectedBrandId || undefined,
            roleFilter,
            searchQuery: gridSearch,
            onlyMatchingScopeEmployees: true,
          })
        : [],
    [runDetail, selectedBrandId, roleFilter, gridSearch]
  );

  const brandCoverageRows = useMemo(
    () =>
      runDetail
        ? runDetail.coverage_results.filter((c) => !selectedBrandId || c.brand_id === selectedBrandId)
        : [],
    [runDetail, selectedBrandId]
  );

  const processRows = useMemo(
    () =>
      runDetail
        ? buildEmployeeRosterRows(runDetail, {
            processId: selectedProcessId || undefined,
            roleFilter,
            searchQuery: gridSearch,
            onlyMatchingScopeEmployees: true,
          })
        : [],
    [runDetail, selectedProcessId, roleFilter, gridSearch]
  );

  const processCoverageRows = useMemo(
    () =>
      runDetail
        ? runDetail.coverage_results.filter(
            (c) => !selectedProcessId || c.process_id === selectedProcessId
          )
        : [],
    [runDetail, selectedProcessId]
  );

  const processBrands = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of processCoverageRows) {
      map.set(c.brand_id, `${c.brand_code} (${c.brand_name})`);
    }
    return Array.from(map.values());
  }, [processCoverageRows]);

  const handleSelectRun = (rid: number) => {
    setSelectedRunId(rid);
    navigate(`/roster/${rid}`, { replace: true });
  };

  const handleOpenEmployeeView = (empId: string) => {
    setSelectedEmployeeId(empId);
    setActiveTab('EMPLOYEE');
  };

  const handleRefresh = () => {
    loadRuns();
    if (selectedRunId !== null) {
      loadDetail(selectedRunId);
    }
  };

  return (
    <div className="space-y-6">
      {/* A. Roster Selection & Filter Controls */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs p-5 space-y-4">
        <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-[#0D9488] to-[#2563EB] text-white flex items-center justify-center shadow-sm shrink-0">
              <CalendarRange className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">Roster Run Selection & Filters</h2>
              <p className="text-xs text-slate-500">
                Select a generated roster run from PostgreSQL to inspect company, pod, brand,
                process, and employee schedules.
              </p>
            </div>
          </div>

          {/* Month / Year Navigation + Period Toggle + Refresh */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center rounded-xl border border-slate-200 bg-slate-50 p-1">
              <button
                type="button"
                onClick={prevMonth}
                className="p-1.5 rounded-lg hover:bg-white text-slate-600 cursor-pointer"
                title="Previous Month"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <select
                value={month}
                onChange={(e) => setPeriod(year, Number(e.target.value))}
                aria-label="Roster month"
                className="bg-transparent px-2 py-1 text-xs font-bold text-slate-800 focus:outline-none"
              >
                {MONTH_NAMES.map((mName, idx) => (
                  <option key={mName} value={idx + 1}>
                    {mName}
                  </option>
                ))}
              </select>
              <select
                value={year}
                onChange={(e) => setPeriod(Number(e.target.value), month)}
                aria-label="Roster year"
                className="bg-transparent px-2 py-1 text-xs font-bold text-slate-800 focus:outline-none"
              >
                {[2025, 2026, 2027, 2028].map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={nextMonth}
                className="p-1.5 rounded-lg hover:bg-white text-slate-600 cursor-pointer"
                title="Next Month"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>

            <button
              type="button"
              onClick={() => setFilterByPeriod((v) => !v)}
              className={`px-3 py-2 rounded-xl border text-xs font-semibold cursor-pointer transition ${
                filterByPeriod
                  ? 'bg-teal-50 text-teal-800 border-teal-200'
                  : 'bg-slate-900 text-white border-slate-900'
              }`}
            >
              {filterByPeriod ? 'Scoped to Period' : 'Showing All Periods'}
            </button>

            <button
              type="button"
              onClick={handleRefresh}
              disabled={loadingRuns || loadingDetail}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer disabled:opacity-50"
            >
              <RefreshCw
                className={`w-3.5 h-3.5 ${loadingRuns || loadingDetail ? 'animate-spin' : ''}`}
              />
              Refresh
            </button>
          </div>
        </div>

        {/* Mode, Status, Run Search & Selector */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 pt-2 border-t border-slate-100">
          <div>
            <label className="text-[11px] font-semibold text-slate-500 block mb-1">
              Generation Mode
            </label>
            <select
              value={modeFilter}
              onChange={(e) => setModeFilter(e.target.value as 'ALL' | RosterMode)}
              aria-label="Filter runs by generation mode"
              className="w-full border border-slate-200 rounded-xl px-3 py-2 text-xs font-medium bg-white text-slate-800"
            >
              <option value="ALL">All Modes</option>
              <option value="STRICT">STRICT</option>
              <option value="DIAGNOSTIC">DIAGNOSTIC</option>
            </select>
          </div>

          <div>
            <label className="text-[11px] font-semibold text-slate-500 block mb-1">
              Run Status
            </label>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as 'ALL' | RosterRunStatus)}
              aria-label="Filter runs by status"
              className="w-full border border-slate-200 rounded-xl px-3 py-2 text-xs font-medium bg-white text-slate-800"
            >
              <option value="ALL">All Statuses</option>
              <option value="OPTIMAL">OPTIMAL</option>
              <option value="FEASIBLE">FEASIBLE</option>
              <option value="PUBLISHED">PUBLISHED</option>
              <option value="SUPERSEDED">SUPERSEDED</option>
              <option value="INFEASIBLE">INFEASIBLE</option>
              <option value="FAILED">FAILED</option>
              <option value="DRAFT">DRAFT</option>
              <option value="GENERATING">GENERATING</option>
            </select>
          </div>

          <div>
            <label className="text-[11px] font-semibold text-slate-500 block mb-1">
              Filter Runs by Name / ID
            </label>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={runSearch}
                onChange={(e) => setRunSearch(e.target.value)}
                placeholder="Search run name or #ID..."
                className="w-full pl-8 pr-3 py-2 text-xs border border-slate-200 rounded-xl bg-white text-slate-800"
              />
            </div>
          </div>

          <div>
            <label className="text-[11px] font-semibold text-slate-500 block mb-1">
              Selected Roster Run ({filteredRuns.length} found)
            </label>
            <select
              value={selectedRunId ?? ''}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isFinite(v) && v > 0) handleSelectRun(v);
              }}
              aria-label="Select roster run"
              disabled={filteredRuns.length === 0}
              className="w-full border border-slate-200 rounded-xl px-3 py-2 text-xs font-semibold bg-white text-slate-900 disabled:bg-slate-50 disabled:text-slate-400"
            >
              {filteredRuns.length === 0 ? (
                <option value="">No roster runs available</option>
              ) : (
                filteredRuns.map((r) => (
                  <option key={r.roster_run_id} value={r.roster_run_id}>
                    #{r.roster_run_id} · {r.roster_name} ({r.year}-
                    {String(r.month).padStart(2, '0')} · {r.mode}/{r.status})
                  </option>
                ))
              )}
            </select>
          </div>
        </div>

        {runsError && (
          <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 flex items-center justify-between gap-3 text-xs text-red-800">
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-red-600 shrink-0" />
              <span>{runsError}</span>
            </div>
            <button
              type="button"
              onClick={loadRuns}
              className="px-3 py-1 rounded-lg bg-white border border-red-200 font-semibold text-red-700 hover:bg-red-100 cursor-pointer shrink-0"
            >
              Retry
            </button>
          </div>
        )}
      </div>

      {/* Loading Runs */}
      {loadingRuns && !runDetail && (
        <div className="bg-white rounded-2xl border border-slate-200 p-12 flex items-center justify-center gap-3 text-slate-600 text-xs font-semibold">
          <Loader2 className="w-5 h-5 text-teal-600 animate-spin" />
          <span>Loading persisted roster runs from PostgreSQL...</span>
        </div>
      )}

      {/* Empty Runs State */}
      {!loadingRuns && !runsError && filteredRuns.length === 0 && !runDetail && (
        <div className="bg-white rounded-2xl border border-slate-200/80 p-12 text-center space-y-3">
          <CalendarRange className="w-10 h-10 text-slate-300 mx-auto" />
          <h3 className="text-sm font-bold text-slate-800">
            No roster runs found for {MONTH_NAMES[month - 1]} {year}
          </h3>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Try switching to another month/year, clearing mode/status filters, or viewing runs
            across all periods.
          </p>
          <div className="flex items-center justify-center gap-2 pt-2">
            {filterByPeriod && (
              <button
                type="button"
                onClick={() => setFilterByPeriod(false)}
                className="px-3.5 py-2 rounded-xl bg-[#0D9488] text-white text-xs font-semibold hover:bg-teal-700 cursor-pointer"
              >
                Show All Periods
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setModeFilter('ALL');
                setStatusFilter('ALL');
                setRunSearch('');
              }}
              className="px-3.5 py-2 rounded-xl border border-slate-200 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50 cursor-pointer"
            >
              Reset Filters
            </button>
          </div>
        </div>
      )}

      {/* Detail Error State */}
      {detailError && (
        <div className="bg-red-50 border border-red-200 rounded-2xl p-5 flex items-center justify-between gap-4 text-xs text-red-800">
          <div className="flex items-center gap-2.5">
            <AlertTriangle className="w-5 h-5 text-red-600 shrink-0" />
            <div>
              <div className="font-bold">Failed to load roster run details</div>
              <div className="mt-0.5">{detailError}</div>
            </div>
          </div>
          {selectedRunId !== null && (
            <button
              type="button"
              onClick={() => loadDetail(selectedRunId)}
              className="px-3.5 py-1.5 rounded-xl bg-white border border-red-200 font-semibold text-red-700 hover:bg-red-100 cursor-pointer shrink-0"
            >
              Retry
            </button>
          )}
        </div>
      )}

      {/* Loading Selected Run Detail */}
      {loadingDetail && (
        <div className="bg-white rounded-2xl border border-slate-200 p-12 flex items-center justify-center gap-3 text-slate-600 text-xs font-semibold">
          <Loader2 className="w-5 h-5 text-teal-600 animate-spin" />
          <span>Reconstructing schedules, assignments, coverage, and ledgers...</span>
        </div>
      )}

      {/* Active Selected Roster Workspace */}
      {!loadingDetail && runDetail && (
        <div className="space-y-6">
          {/* Selected Run Header Banner */}
          <div className="bg-white rounded-2xl border border-slate-200/80 px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3 flex-wrap">
              <span className="text-xs font-mono font-bold px-2 py-0.5 rounded bg-slate-900 text-white">
                Run #{runDetail.roster_run_id}
              </span>
              <span className="text-sm font-bold text-slate-900">{runDetail.roster_name}</span>
              <span
                className={`text-[11px] font-bold px-2 py-0.5 rounded border ${
                  RUN_STATUS_STYLES[runDetail.status] || 'bg-slate-100 text-slate-700 border-slate-200'
                }`}
              >
                {runDetail.status}
              </span>
              <span className="text-xs font-mono text-slate-500">
                {runDetail.start_date} .. {runDetail.end_date} &middot; {runDetail.region_code}
              </span>
            </div>
            <div className="text-xs text-slate-500">
              Solver: <span className="font-mono font-semibold text-slate-700">{runDetail.solver_status || '—'}</span>
              {runDetail.runtime_seconds !== null && runDetail.runtime_seconds !== undefined && (
                <span> ({runDetail.runtime_seconds}s)</span>
              )}
            </div>
          </div>

          {/* Summary KPI Cards */}
          <RosterSummaryCards detail={runDetail} />

          {/* Infeasible / Solution-less Run Notice */}
          {!runDetail.has_solution && (
            <div className="bg-amber-50 border border-amber-200 rounded-2xl p-5 text-xs text-amber-900 flex items-start gap-3">
              <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
              <div>
                <div className="font-bold">
                  Run #{runDetail.roster_run_id} has status {runDetail.status} without generated
                  day schedules
                </div>
                <p className="mt-1 text-amber-800">{runDetail.publishability_reason}</p>
              </div>
            </div>
          )}

          {/* View Navigation Tabs */}
          <div className="bg-white rounded-2xl border border-slate-200/80 p-1.5 inline-flex flex-wrap gap-1 shadow-2xs">
            {TAB_ITEMS.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold transition cursor-pointer ${
                    isActive
                      ? 'bg-[#0D9488] text-white shadow-sm'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>

          {/* B. Company-wide View */}
          {activeTab === 'COMPANY' && (
            <div className="space-y-6">
              <RosterGridCalendar
                key={`company-grid-${runDetail.roster_run_id}`}
                title="Company-wide Monthly Roster"
                subtitle="All employees, daily shifts, weekly offs, leave/holiday status, and brand/process role allocations."
                rows={companyRows}
                dateColumns={dateColumns}
                shiftsById={shiftsById}
                searchQuery={gridSearch}
                onSearchChange={setGridSearch}
                roleFilter={roleFilter}
                onRoleFilterChange={setRoleFilter}
                onSelectEmployeeView={handleOpenEmployeeView}
              />
              <CoverageSummaryPanel
                key={`company-cov-${runDetail.roster_run_id}`}
                title="Company-wide Daily Brand & Process Coverage"
                subtitle="Operating staffing targets versus actual scheduled headcount across all brands and processes."
                coverageRows={runDetail.coverage_results}
              />
            </div>
          )}

          {/* C. Pod-wise View */}
          {activeTab === 'POD' && (
            <div className="space-y-5">
              <div className="bg-white rounded-2xl border border-slate-200/80 p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div>
                  <label
                    htmlFor="pod-selector"
                    className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 block"
                  >
                    Select Operational Pod
                  </label>
                  <select
                    id="pod-selector"
                    value={selectedPodId}
                    onChange={(e) => setSelectedPodId(e.target.value)}
                    className="mt-1 border border-slate-200 rounded-xl px-3 py-2 text-sm font-bold text-slate-900 bg-white min-w-[260px]"
                  >
                    <option value="">All Pods ({availablePods.length})</option>
                    {availablePods.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="text-xs text-slate-600">
                  Pod Members in View:{' '}
                  <span className="font-bold text-slate-900">{podRows.length}</span> &middot; Total
                  Work Hours:{' '}
                  <span className="font-mono font-bold text-slate-900">
                    {podRows
                      .reduce((s, r) => s + (r.workload?.total_allocated_workload_hours ?? 0), 0)
                      .toFixed(1)}
                    h
                  </span>
                </div>
              </div>

              <RosterGridCalendar
                key={`pod-grid-${runDetail.roster_run_id}-${selectedPodId}`}
                title={`Pod-wise Roster${
                  selectedPodId
                    ? ` — ${availablePods.find((p) => p.id === selectedPodId)?.label || selectedPodId}`
                    : ''
                }`}
                subtitle="Employees belonging to the selected pod, daily schedules, shift windows, and workloads."
                rows={podRows}
                dateColumns={dateColumns}
                shiftsById={shiftsById}
                searchQuery={gridSearch}
                onSearchChange={setGridSearch}
                roleFilter={roleFilter}
                onRoleFilterChange={setRoleFilter}
                onSelectEmployeeView={handleOpenEmployeeView}
                emptyMessage="No employees in this pod match the selected filters."
              />

              <CoverageSummaryPanel
                key={`pod-cov-${runDetail.roster_run_id}-${selectedPodId}`}
                title="Pod Coverage Footprint"
                subtitle="Daily brand/process coverage slots staffed by members of this pod."
                coverageRows={podCoverageRows}
              />
            </div>
          )}

          {/* D. Brand-wise View */}
          {activeTab === 'BRAND' && (
            <div className="space-y-5">
              <div className="bg-white rounded-2xl border border-slate-200/80 p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div>
                  <label
                    htmlFor="brand-selector"
                    className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 block"
                  >
                    Select Brand
                  </label>
                  <select
                    id="brand-selector"
                    value={selectedBrandId}
                    onChange={(e) => setSelectedBrandId(e.target.value)}
                    className="mt-1 border border-slate-200 rounded-xl px-3 py-2 text-sm font-bold text-slate-900 bg-white min-w-[260px]"
                  >
                    <option value="">All Brands ({availableBrands.length})</option>
                    {availableBrands.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="text-xs text-slate-600">
                  Assigned Employees:{' '}
                  <span className="font-bold text-slate-900">{brandRows.length}</span> &middot;
                  Operating Slots:{' '}
                  <span className="font-bold text-slate-900">
                    {brandCoverageRows.filter((c) => c.is_operating).length}
                  </span>
                </div>
              </div>

              <RosterGridCalendar
                key={`brand-grid-${runDetail.roster_run_id}-${selectedBrandId}`}
                title={`Brand-wise Roster${
                  selectedBrandId
                    ? ` — ${availableBrands.find((b) => b.id === selectedBrandId)?.label || selectedBrandId}`
                    : ''
                }`}
                subtitle="Employees allocated to the selected brand with exact PRIMARY, BACKUP, and TEMPORARY roles."
                rows={brandRows}
                dateColumns={dateColumns}
                shiftsById={shiftsById}
                searchQuery={gridSearch}
                onSearchChange={setGridSearch}
                roleFilter={roleFilter}
                onRoleFilterChange={setRoleFilter}
                onSelectEmployeeView={handleOpenEmployeeView}
                emptyMessage="No employees have assignments for the selected brand in this roster run."
              />

              <CoverageSummaryPanel
                key={`brand-cov-${runDetail.roster_run_id}-${selectedBrandId}`}
                title="Brand Daily Coverage"
                subtitle="Process coverage requirements and actual assigned staffing for this brand."
                coverageRows={brandCoverageRows}
                showBrandColumn={false}
              />
            </div>
          )}

          {/* E. Process-wise View */}
          {activeTab === 'PROCESS' && (
            <div className="space-y-5">
              <div className="bg-white rounded-2xl border border-slate-200/80 p-4 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
                <div>
                  <label
                    htmlFor="process-selector"
                    className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 block"
                  >
                    Select Process
                  </label>
                  <select
                    id="process-selector"
                    value={selectedProcessId}
                    onChange={(e) => setSelectedProcessId(e.target.value)}
                    className="mt-1 border border-slate-200 rounded-xl px-3 py-2 text-sm font-bold text-slate-900 bg-white min-w-[260px]"
                  >
                    <option value="">All Processes ({availableProcesses.length})</option>
                    {availableProcesses.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="text-slate-500 font-semibold mr-1">Associated Brands:</span>
                  {processBrands.length === 0 ? (
                    <span className="text-slate-400 italic">None in operating coverage</span>
                  ) : (
                    processBrands.slice(0, 8).map((label) => (
                      <span
                        key={label}
                        className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-medium"
                      >
                        {label}
                      </span>
                    ))
                  )}
                  {processBrands.length > 8 && (
                    <span className="text-[11px] text-slate-500">
                      +{processBrands.length - 8} more
                    </span>
                  )}
                </div>
              </div>

              <RosterGridCalendar
                key={`proc-grid-${runDetail.roster_run_id}-${selectedProcessId}`}
                title={`Process-wise Roster${
                  selectedProcessId
                    ? ` — ${availableProcesses.find((p) => p.id === selectedProcessId)?.label || selectedProcessId}`
                    : ''
                }`}
                subtitle="Employees executing the selected process across brands, with daily shift and role breakdown."
                rows={processRows}
                dateColumns={dateColumns}
                shiftsById={shiftsById}
                searchQuery={gridSearch}
                onSearchChange={setGridSearch}
                roleFilter={roleFilter}
                onRoleFilterChange={setRoleFilter}
                onSelectEmployeeView={handleOpenEmployeeView}
                emptyMessage="No employees have assignments for the selected process in this roster run."
              />

              <CoverageSummaryPanel
                key={`proc-cov-${runDetail.roster_run_id}-${selectedProcessId}`}
                title="Process Required vs. Actual Coverage & Gaps"
                subtitle="Daily staffing requirements across associated brands, highlighting shortages and overstaffing."
                coverageRows={processCoverageRows}
                showProcessColumn={false}
              />
            </div>
          )}

          {/* F. Employee-wise View */}
          {activeTab === 'EMPLOYEE' && (
            <EmployeeRosterCalendarView
              detail={runDetail}
              shiftsById={shiftsById}
              selectedEmployeeId={selectedEmployeeId}
              onSelectEmployee={setSelectedEmployeeId}
            />
          )}
        </div>
      )}
    </div>
  );
};
