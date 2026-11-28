import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ShieldAlert,
  Users,
  CheckCircle2,
  Search,
  RefreshCw,
  ChevronLeft,
  ChevronRight,
  X,
  CalendarRange,
  ExternalLink,
  Loader2,
  FilterX,
  BarChart3,
  Clock,
  Building2,
  Activity,
  Layers,
} from 'lucide-react';
import {
  fetchBrands,
  fetchEmployees,
  fetchPods,
  fetchProcesses,
  type Brand,
  type Employee,
  type Pod,
  type Process,
} from '../../api/client';
import { MONTH_NAMES, usePlanningPeriod } from '../../context/PlanningPeriodContext';
import { formatApiErrorMessage } from '../../services/api';
import { getRosterRunDetail, listRosterRuns } from '../../services/rosters';
import type {
  RosterRunDetailResponse,
  RosterRunListItem,
} from '../../types/roster';
import { RUN_STATUS_STYLES } from '../roster/rosterViewHelpers';
import {
  CATEGORY_LABELS,
  RESOLUTION_STATUS_BADGE,
  SEVERITY_BADGE_CLASS,
  analyzeOperatingCoverageShortages,
  computeConflictMetrics,
  enrichConflicts,
  filterEnrichedConflicts,
  type ConflictFilterCriteria,
  type EnrichedConflict,
} from './conflictHelpers';

const INITIAL_FILTERS: ConflictFilterCriteria = {
  category: '',
  severity: '',
  resolutionStatus: '',
  employeeId: '',
  podId: '',
  brandId: '',
  processId: '',
  conflictDate: '',
  searchQuery: '',
};

export const ConflictDashboardView: React.FC = () => {
  const { runId: routeRunIdParam } = useParams<{ runId?: string }>();
  const navigate = useNavigate();
  const { year, month, setPeriod, prevMonth, nextMonth } = usePlanningPeriod();

  const [filterByPeriod, setFilterByPeriod] = useState<boolean>(true);
  const [runs, setRuns] = useState<RosterRunListItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(() => {
    const parsed = routeRunIdParam ? Number(routeRunIdParam) : NaN;
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  });
  const [runDetail, setRunDetail] = useState<RosterRunDetailResponse | null>(null);

  // Master metadata lookups for Pod/Brand/Process/Employee names
  const [employeesList, setEmployeesList] = useState<Employee[]>([]);
  const [podsList, setPodsList] = useState<Pod[]>([]);
  const [brandsList, setBrandsList] = useState<Brand[]>([]);
  const [processesList, setProcessesList] = useState<Process[]>([]);

  // Filters & table pagination
  const [filters, setFilters] = useState<ConflictFilterCriteria>(INITIAL_FILTERS);
  const [selectedConflict, setSelectedConflict] = useState<EnrichedConflict | null>(null);
  const [page, setPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(20);
  const [showClosedSlots, setShowClosedSlots] = useState<boolean>(false);

  // Loading & error states
  const [loadingRuns, setLoadingRuns] = useState<boolean>(true);
  const [loadingDetail, setLoadingDetail] = useState<boolean>(false);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  const isInitialRouteSyncRef = React.useRef(true);

  useEffect(() => {
    let active = true;
    const loadAllEmployees = async (): Promise<Employee[]> => {
      const pageSize = 100;
      const first = await fetchEmployees({ skip: 0, limit: pageSize });
      const all = [...(first.items || [])];
      for (let skip = pageSize; skip < first.total; skip += pageSize) {
        const next = await fetchEmployees({ skip, limit: pageSize });
        all.push(...(next.items || []));
      }
      return all;
    };

    Promise.all([
      loadAllEmployees().catch(() => []),
      fetchPods().catch(() => []),
      fetchBrands({ limit: 100 }).then((r) => r.items).catch(() => []),
      fetchProcesses().catch(() => []),
    ]).then(([emps, pods, brands, procs]) => {
      if (!active) return;
      setEmployeesList(emps);
      setPodsList(pods);
      setBrandsList(brands);
      setProcessesList(procs);
    });
    return () => {
      active = false;
    };
  }, []);

  const loadRuns = useCallback(async () => {
    setLoadingRuns(true);
    setRunsError(null);
    try {
      const res = await listRosterRuns({
        year: filterByPeriod ? year : undefined,
        month: filterByPeriod ? month : undefined,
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
        if (prev && res.items.some((r) => r.roster_run_id === prev)) return prev;
        return res.items[0]?.roster_run_id ?? null;
      });
    } catch (err) {
      setRunsError(formatApiErrorMessage(err));
      setRuns([]);
    } finally {
      setLoadingRuns(false);
    }
  }, [filterByPeriod, year, month, routeRunIdParam]);

  useEffect(() => {
    loadRuns();
  }, [loadRuns]);

  const loadDetail = useCallback(async (rid: number) => {
    setLoadingDetail(true);
    setDetailError(null);
    setSelectedConflict(null);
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

  const lookups = useMemo(() => {
    const employeesById: Record<string, Employee> = {};
    for (const e of employeesList) employeesById[e.employee_id] = e;
    const podsById: Record<string, Pod> = {};
    for (const p of podsList) podsById[p.pod_id] = p;
    const brandsById: Record<string, Brand> = {};
    for (const b of brandsList) brandsById[b.brand_id] = b;
    const processesById: Record<string, Process> = {};
    for (const pr of processesList) processesById[pr.process_id] = pr;
    return { employeesById, podsById, brandsById, processesById };
  }, [employeesList, podsList, brandsList, processesList]);

  const enrichedConflicts = useMemo(
    () => (runDetail ? enrichConflicts(runDetail, lookups) : []),
    [runDetail, lookups]
  );

  const metrics = useMemo(() => computeConflictMetrics(enrichedConflicts), [enrichedConflicts]);

  const filteredConflicts = useMemo(
    () => filterEnrichedConflicts(enrichedConflicts, filters),
    [enrichedConflicts, filters]
  );

  const totalPages = Math.max(1, Math.ceil(filteredConflicts.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pagedConflicts = useMemo(
    () => filteredConflicts.slice((safePage - 1) * pageSize, safePage * pageSize),
    [filteredConflicts, safePage, pageSize]
  );

  const coverageGapAnalysis = useMemo(
    () =>
      runDetail
        ? analyzeOperatingCoverageShortages(runDetail.coverage_results, {
            brandId: filters.brandId || undefined,
            processId: filters.processId || undefined,
            workDate: filters.conflictDate || undefined,
          })
        : {
            metrics: {
              operatingSlotsCount: 0,
              understaffedSlotsCount: 0,
              overstaffedSlotsCount: 0,
              metSlotsCount: 0,
              closedSlotsCount: 0,
              totalShortageHeadcount: 0,
              totalRequiredMinOnShortageSlots: 0,
              totalAssignedOnShortageSlots: 0,
            },
            shortageSlots: [],
            closedSlots: [],
            byBrandProcess: [],
          },
    [runDetail, filters.brandId, filters.processId, filters.conflictDate]
  );

  const availableConflictDates = useMemo(() => {
    const dates = new Set<string>();
    for (const c of enrichedConflicts) {
      if (c.conflict_date) dates.add(c.conflict_date);
    }
    return Array.from(dates).sort();
  }, [enrichedConflicts]);

  const hasActiveFilters = Object.values(filters).some((v) => v !== '');

  const updateFilter = <K extends keyof ConflictFilterCriteria>(
    key: K,
    value: ConflictFilterCriteria[K]
  ) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPage(1);
  };

  const handleClearFilters = () => {
    setFilters(INITIAL_FILTERS);
    setPage(1);
  };

  const handleSelectRun = (rid: number) => {
    setSelectedRunId(rid);
    navigate(`/conflicts/${rid}`, { replace: true });
  };

  return (
    <div className="space-y-6">
      {/* Run & Period Controls */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs p-5 space-y-4">
        <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-amber-500 to-red-600 text-white flex items-center justify-center shadow-sm shrink-0">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">Conflict & Shortage Inspector</h2>
              <p className="text-xs text-slate-500">
                Audit persisted constraint violations, preference mismatches, and operating coverage
                gaps per roster run.
              </p>
            </div>
          </div>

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
                aria-label="Conflict roster month"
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
                aria-label="Conflict roster year"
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
              {filterByPeriod ? 'Scoped to Period' : 'All Periods'}
            </button>

            <button
              type="button"
              onClick={() => {
                loadRuns();
                if (selectedRunId !== null) loadDetail(selectedRunId);
              }}
              disabled={loadingRuns || loadingDetail}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer disabled:opacity-50"
            >
              <RefreshCw
                className={`w-3.5 h-3.5 ${loadingRuns || loadingDetail ? 'animate-spin' : ''}`}
              />
              Refresh
            </button>

            {selectedRunId !== null && (
              <button
                type="button"
                onClick={() => navigate(`/roster/${selectedRunId}`)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#0D9488] text-white hover:bg-teal-700 text-xs font-semibold cursor-pointer"
              >
                <CalendarRange className="w-3.5 h-3.5" />
                Open in Roster Workspace
              </button>
            )}
          </div>
        </div>

        {/* Roster Run Selector */}
        <div className="pt-3 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center gap-3">
          <label
            htmlFor="conflict-run-selector"
            className="text-xs font-semibold text-slate-600 shrink-0"
          >
            Roster Run ({runs.length}):
          </label>
          <select
            id="conflict-run-selector"
            value={selectedRunId ?? ''}
            onChange={(e) => {
              const v = Number(e.target.value);
              if (Number.isFinite(v) && v > 0) handleSelectRun(v);
            }}
            disabled={runs.length === 0}
            className="flex-1 max-w-2xl border border-slate-200 rounded-xl px-3 py-2 text-xs font-semibold bg-white text-slate-900 disabled:bg-slate-50"
          >
            {runs.length === 0 ? (
              <option value="">No roster runs available</option>
            ) : (
              runs.map((r) => (
                <option key={r.roster_run_id} value={r.roster_run_id}>
                  #{r.roster_run_id} · {r.roster_name} ({r.year}-
                  {String(r.month).padStart(2, '0')} · {r.mode}/{r.status} · Conflicts:{' '}
                  {r.total_conflicts}, Shortages: {r.total_shortage_headcount})
                </option>
              ))
            )}
          </select>

          {runDetail && (
            <span
              className={`text-[11px] font-bold px-2.5 py-1 rounded-lg border ${
                RUN_STATUS_STYLES[runDetail.status] || 'bg-slate-100 text-slate-700 border-slate-200'
              }`}
            >
              {runDetail.mode} · {runDetail.status}
            </span>
          )}
        </div>

        {runsError && (
          <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 flex items-center justify-between gap-3 text-xs text-red-800">
            <span>{runsError}</span>
            <button
              type="button"
              onClick={loadRuns}
              className="px-3 py-1 rounded-lg bg-white border border-red-200 font-semibold cursor-pointer"
            >
              Retry
            </button>
          </div>
        )}
      </div>

      {/* Loading / Empty / Error States */}
      {loadingRuns && !runDetail && (
        <div className="bg-white rounded-2xl border border-slate-200 p-12 flex items-center justify-center gap-3 text-slate-600 text-xs font-semibold">
          <Loader2 className="w-5 h-5 text-teal-600 animate-spin" />
          <span>Loading persisted roster runs...</span>
        </div>
      )}

      {!loadingRuns && !runsError && runs.length === 0 && !runDetail && (
        <div className="bg-white rounded-2xl border border-slate-200/80 p-12 text-center space-y-3">
          <AlertTriangle className="w-10 h-10 text-slate-300 mx-auto" />
          <h3 className="text-sm font-bold text-slate-800">
            No roster runs found for {MONTH_NAMES[month - 1]} {year}
          </h3>
          <p className="text-xs text-slate-500">
            Switch planning month or view all periods to inspect persisted conflicts.
          </p>
          {filterByPeriod && (
            <button
              type="button"
              onClick={() => setFilterByPeriod(false)}
              className="px-4 py-2 rounded-xl bg-[#0D9488] text-white text-xs font-semibold hover:bg-teal-700 cursor-pointer"
            >
              Show All Periods
            </button>
          )}
        </div>
      )}

      {detailError && (
        <div className="bg-red-50 border border-red-200 rounded-2xl p-5 flex items-center justify-between text-xs text-red-800">
          <div>
            <div className="font-bold">Failed to load conflict data</div>
            <div className="mt-0.5">{detailError}</div>
          </div>
          {selectedRunId !== null && (
            <button
              type="button"
              onClick={() => loadDetail(selectedRunId)}
              className="px-3 py-1.5 rounded-xl bg-white border border-red-200 font-semibold cursor-pointer"
            >
              Retry
            </button>
          )}
        </div>
      )}

      {loadingDetail && (
        <div className="bg-white rounded-2xl border border-slate-200 p-12 flex items-center justify-center gap-3 text-slate-600 text-xs font-semibold">
          <Loader2 className="w-5 h-5 text-teal-600 animate-spin" />
          <span>Loading conflicts and operating coverage gaps...</span>
        </div>
      )}

      {!loadingDetail && runDetail && (
        <>
          {/* 2. Dashboard Summary Metrics */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
            <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Total Conflicts
                </span>
                <AlertTriangle className="w-4 h-4 text-slate-500" />
              </div>
              <div className="text-2xl font-bold text-slate-900">{metrics.totalConflicts}</div>
              <p className="text-[11px] text-slate-500 mt-1">
                Filtered: {filteredConflicts.length} shown
              </p>
            </div>

            <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Hard Violations
                </span>
                <ShieldAlert className="w-4 h-4 text-red-600" />
              </div>
              <div
                className={`text-2xl font-bold ${
                  metrics.hardConstraintViolations > 0 ? 'text-red-700' : 'text-emerald-700'
                }`}
              >
                {metrics.hardConstraintViolations}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">HARD_CONSTRAINT_ERROR</p>
            </div>

            <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Coverage Shortages
                </span>
                <BarChart3 className="w-4 h-4 text-orange-600" />
              </div>
              <div
                className={`text-2xl font-bold ${
                  metrics.coverageShortageConflicts > 0 ? 'text-orange-700' : 'text-emerald-700'
                }`}
              >
                {metrics.coverageShortageConflicts}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">
                Total headcount gap: {coverageGapAnalysis.metrics.totalShortageHeadcount}
              </p>
            </div>

            <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Employee Conflicts
                </span>
                <Users className="w-4 h-4 text-blue-600" />
              </div>
              <div className="text-2xl font-bold text-slate-900">
                {metrics.employeeSchedulingConflicts}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">Linked to an employee record</p>
            </div>

            <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs">
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Unresolved
                </span>
                <Clock className="w-4 h-4 text-amber-600" />
              </div>
              <div className="text-2xl font-bold text-slate-900">{metrics.unresolvedConflicts}</div>
              <p className="text-[11px] text-slate-500 mt-1">Status OPEN or ACKNOWLEDGED</p>
            </div>
          </div>

          {/* Severity & Category Breakdown Bar */}
          <div className="bg-white rounded-2xl border border-slate-200/80 px-5 py-3.5 flex flex-wrap items-center justify-between gap-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-bold text-slate-500 uppercase tracking-wider text-[10px]">
                By Severity:
              </span>
              {(['CRITICAL', 'ERROR', 'WARNING', 'INFO'] as const).map((sev) => (
                <button
                  key={sev}
                  type="button"
                  onClick={() => updateFilter('severity', filters.severity === sev ? '' : sev)}
                  className={`px-2 py-0.5 rounded-md border font-semibold cursor-pointer transition ${
                    filters.severity === sev ? 'ring-2 ring-teal-500/40' : ''
                  } ${SEVERITY_BADGE_CLASS[sev]}`}
                >
                  {sev}: {metrics.bySeverity[sev] || 0}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="font-bold text-slate-500 uppercase tracking-wider text-[10px]">
                By Category:
              </span>
              {Object.entries(CATEGORY_LABELS).map(([catKey, meta]) => (
                <button
                  key={catKey}
                  type="button"
                  onClick={() => updateFilter('category', filters.category === catKey ? '' : catKey)}
                  className={`px-2 py-0.5 rounded-md border font-semibold cursor-pointer transition ${
                    filters.category === catKey ? 'ring-2 ring-teal-500/40' : ''
                  } ${meta.badgeClass}`}
                >
                  {meta.label}: {metrics.byCategory[catKey] || 0}
                </button>
              ))}
            </div>
          </div>

          {/* 3. Conflict Filtering */}
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Filter Conflicts</h3>
              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={handleClearFilters}
                  className="inline-flex items-center gap-1.5 text-xs font-semibold text-teal-700 hover:text-teal-900 cursor-pointer"
                >
                  <FilterX className="w-3.5 h-3.5" />
                  Clear Filters
                </button>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5 gap-3 text-xs">
              <div className="relative sm:col-span-2 lg:col-span-1">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={filters.searchQuery}
                  onChange={(e) => updateFilter('searchQuery', e.target.value)}
                  placeholder="Search code, message, ID..."
                  aria-label="Search conflicts"
                  className="w-full pl-8 pr-3 py-2 border border-slate-200 rounded-xl bg-white text-slate-800"
                />
              </div>

              <select
                value={filters.category}
                onChange={(e) => updateFilter('category', e.target.value)}
                aria-label="Filter by conflict category"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Categories</option>
                <option value="HARD_CONSTRAINT_ERROR">Hard Constraint Error</option>
                <option value="DIAGNOSTIC_SHORTAGE">Diagnostic Shortage</option>
                <option value="WARNING">Warning</option>
                <option value="PREFERENCE">Preference</option>
              </select>

              <select
                value={filters.severity}
                onChange={(e) => updateFilter('severity', e.target.value)}
                aria-label="Filter by severity"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Severities</option>
                <option value="CRITICAL">CRITICAL</option>
                <option value="ERROR">ERROR</option>
                <option value="WARNING">WARNING</option>
                <option value="INFO">INFO</option>
              </select>

              <select
                value={filters.resolutionStatus}
                onChange={(e) => updateFilter('resolutionStatus', e.target.value)}
                aria-label="Filter by conflict status"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Conflict Statuses</option>
                <option value="OPEN">OPEN</option>
                <option value="ACKNOWLEDGED">ACKNOWLEDGED</option>
                <option value="RESOLVED">RESOLVED</option>
                <option value="WAIVED">WAIVED</option>
              </select>

              <select
                value={filters.conflictDate}
                onChange={(e) => updateFilter('conflictDate', e.target.value)}
                aria-label="Filter by conflict date"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Dates ({availableConflictDates.length})</option>
                {availableConflictDates.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>

              <select
                value={filters.podId}
                onChange={(e) => updateFilter('podId', e.target.value)}
                aria-label="Filter by pod"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Pods ({podsList.length})</option>
                {podsList.map((p) => (
                  <option key={p.pod_id} value={p.pod_id}>
                    {p.pod_code} — {p.pod_name}
                  </option>
                ))}
              </select>

              <select
                value={filters.employeeId}
                onChange={(e) => updateFilter('employeeId', e.target.value)}
                aria-label="Filter by employee"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Employees ({employeesList.length})</option>
                {employeesList.map((emp) => (
                  <option key={emp.employee_id} value={emp.employee_id}>
                    {emp.employee_code} — {emp.full_name || `${emp.first_name} ${emp.last_name || ''}`.trim()}
                  </option>
                ))}
              </select>

              <select
                value={filters.brandId}
                onChange={(e) => updateFilter('brandId', e.target.value)}
                aria-label="Filter by brand"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Brands ({brandsList.length})</option>
                {brandsList.map((b) => (
                  <option key={b.brand_id} value={b.brand_id}>
                    {b.brand_code} — {b.brand_name}
                  </option>
                ))}
              </select>

              <select
                value={filters.processId}
                onChange={(e) => updateFilter('processId', e.target.value)}
                aria-label="Filter by process"
                className="border border-slate-200 rounded-xl px-3 py-2 bg-white text-slate-700"
              >
                <option value="">All Processes ({processesList.length})</option>
                {processesList.map((pr) => (
                  <option key={pr.process_id} value={pr.process_id}>
                    {pr.process_code} — {pr.process_name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* 4 & 5. Detailed Conflict Table + Side/Bottom Details Panel */}
          <div className="grid grid-cols-1 xl:grid-cols-3 gap-5 items-start">
            <div
              className={`${
                selectedConflict ? 'xl:col-span-2' : 'xl:col-span-3'
              } bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden`}
            >
              <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900">
                  Persisted Conflicts ({filteredConflicts.length})
                </h3>
                <select
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  aria-label="Conflicts per page"
                  className="border border-slate-200 rounded-lg px-2 py-1 text-xs bg-white text-slate-700"
                >
                  <option value={20}>20 / page</option>
                  <option value={50}>50 / page</option>
                  <option value={100}>100 / page</option>
                </select>
              </div>

              {pagedConflicts.length === 0 ? (
                <div className="p-10 text-center space-y-2">
                  <CheckCircle2 className="w-8 h-8 text-emerald-500 mx-auto" />
                  <div className="text-xs font-bold text-slate-800">
                    {metrics.totalConflicts === 0
                      ? 'Zero conflicts recorded on this roster run'
                      : 'No conflicts match your active filters'}
                  </div>
                  {hasActiveFilters && (
                    <button
                      type="button"
                      onClick={handleClearFilters}
                      className="text-xs font-semibold text-teal-700 hover:underline cursor-pointer"
                    >
                      Clear filters to see all {metrics.totalConflicts} conflicts
                    </button>
                  )}
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                        <th className="py-2.5 px-3">ID / Code</th>
                        <th className="py-2.5 px-3">Category</th>
                        <th className="py-2.5 px-3">Severity</th>
                        <th className="py-2.5 px-3">Date</th>
                        <th className="py-2.5 px-3">Employee / Pod</th>
                        <th className="py-2.5 px-3">Brand / Process</th>
                        <th className="py-2.5 px-3">Expected vs Actual</th>
                        <th className="py-2.5 px-3">Description</th>
                        <th className="py-2.5 px-3">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {pagedConflicts.map((c) => {
                        const catMeta = CATEGORY_LABELS[c.conflict_category] || {
                          label: c.conflict_category,
                          badgeClass: 'bg-slate-100 text-slate-700 border-slate-200',
                        };
                        const sevClass =
                          SEVERITY_BADGE_CLASS[c.severity] ||
                          'bg-slate-100 text-slate-700 border-slate-200';
                        const resClass =
                          RESOLUTION_STATUS_BADGE[c.resolution_status] ||
                          'bg-slate-100 text-slate-700 border-slate-200';
                        const isSelected = selectedConflict?.conflict_id === c.conflict_id;

                        return (
                          <tr
                            key={c.conflict_id}
                            onClick={() => setSelectedConflict(c)}
                            className={`cursor-pointer transition ${
                              isSelected ? 'bg-teal-50/70' : 'hover:bg-slate-50/90'
                            }`}
                          >
                            <td className="py-2.5 px-3 font-mono whitespace-nowrap">
                              <div className="font-bold text-slate-800">#{c.conflict_id}</div>
                              <div className="text-[10px] text-slate-500">{c.conflict_code}</div>
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              <span
                                className={`inline-block px-2 py-0.5 rounded border text-[10px] font-bold ${catMeta.badgeClass}`}
                              >
                                {catMeta.label}
                              </span>
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              <span
                                className={`inline-block px-2 py-0.5 rounded border text-[10px] font-bold ${sevClass}`}
                              >
                                {c.severity}
                              </span>
                            </td>
                            <td className="py-2.5 px-3 font-mono text-slate-700 whitespace-nowrap">
                              {c.conflict_date || '—'}
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              {c.employee_id ? (
                                <div>
                                  <div className="font-semibold text-slate-900">
                                    {c.employeeName || c.employee_id}
                                  </div>
                                  <div className="text-[10px] font-mono text-slate-500">
                                    {c.employeeCode || c.employee_id}
                                    {c.podCode ? ` · ${c.podCode}` : ''}
                                  </div>
                                </div>
                              ) : (
                                <span className="text-slate-400">—</span>
                              )}
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              {c.brand_id || c.process_id ? (
                                <div>
                                  <div className="font-medium text-slate-800">
                                    {c.brandCode || c.brand_id || '—'}
                                  </div>
                                  <div className="text-[10px] text-slate-500">
                                    {c.processCode || c.process_id || '—'}
                                  </div>
                                </div>
                              ) : (
                                <span className="text-slate-400">—</span>
                              )}
                            </td>
                            <td className="py-2.5 px-3 font-mono whitespace-nowrap text-slate-700">
                              {c.required_value !== null && c.required_value !== undefined
                                ? `${c.required_value} / ${c.actual_value ?? 0}`
                                : '—'}
                            </td>
                            <td className="py-2.5 px-3 max-w-xs">
                              <p className="text-slate-700 line-clamp-2">{c.message}</p>
                            </td>
                            <td className="py-2.5 px-3 whitespace-nowrap">
                              <span
                                className={`inline-block px-2 py-0.5 rounded border text-[10px] font-bold ${resClass}`}
                              >
                                {c.resolution_status}
                              </span>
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
                    {Math.min(safePage * pageSize, filteredConflicts.length)} of{' '}
                    {filteredConflicts.length}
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

            {/* 5. Selected Conflict Detail Panel */}
            {selectedConflict && (
              <div className="bg-white rounded-2xl border border-teal-200 shadow-sm p-5 space-y-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="text-[11px] font-mono font-bold text-slate-500">
                      Conflict #{selectedConflict.conflict_id}
                    </span>
                    <h4 className="text-sm font-bold text-slate-900 mt-0.5 break-all">
                      {selectedConflict.conflict_code}
                    </h4>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedConflict(null)}
                    className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
                    aria-label="Close conflict details"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                <div className="flex flex-wrap gap-1.5 text-[10px] font-bold">
                  <span
                    className={`px-2 py-0.5 rounded border ${
                      (CATEGORY_LABELS[selectedConflict.conflict_category] || { badgeClass: '' })
                        .badgeClass
                    }`}
                  >
                    {selectedConflict.conflict_category}
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded border ${
                      SEVERITY_BADGE_CLASS[selectedConflict.severity] || ''
                    }`}
                  >
                    {selectedConflict.severity}
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded border ${
                      RESOLUTION_STATUS_BADGE[selectedConflict.resolution_status] || ''
                    }`}
                  >
                    {selectedConflict.resolution_status}
                  </span>
                </div>

                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80 text-xs text-slate-800 leading-relaxed">
                  {selectedConflict.message}
                </div>

                <dl className="space-y-2 text-xs">
                  <div className="flex justify-between gap-2 py-1 border-b border-slate-100">
                    <dt className="text-slate-500">Affected Date</dt>
                    <dd className="font-mono font-semibold text-slate-900">
                      {selectedConflict.conflict_date || 'Run-level / N/A'}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2 py-1 border-b border-slate-100">
                    <dt className="text-slate-500">Employee</dt>
                    <dd className="font-semibold text-slate-900 text-right">
                      {selectedConflict.employee_id
                        ? `${selectedConflict.employeeName || selectedConflict.employee_id} (${
                            selectedConflict.employeeCode || selectedConflict.employee_id
                          })`
                        : 'N/A'}
                    </dd>
                  </div>
                  {selectedConflict.podId && (
                    <div className="flex justify-between gap-2 py-1 border-b border-slate-100">
                      <dt className="text-slate-500 inline-flex items-center gap-1">
                        <Layers className="w-3 h-3" /> Pod
                      </dt>
                      <dd className="font-medium text-slate-800">
                        {selectedConflict.podName || selectedConflict.podCode || selectedConflict.podId}
                      </dd>
                    </div>
                  )}
                  <div className="flex justify-between gap-2 py-1 border-b border-slate-100">
                    <dt className="text-slate-500 inline-flex items-center gap-1">
                      <Building2 className="w-3 h-3" /> Brand
                    </dt>
                    <dd className="font-medium text-slate-800 text-right">
                      {selectedConflict.brand_id
                        ? `${selectedConflict.brandName || selectedConflict.brand_id} (${
                            selectedConflict.brandCode || selectedConflict.brand_id
                          })`
                        : 'N/A'}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2 py-1 border-b border-slate-100">
                    <dt className="text-slate-500 inline-flex items-center gap-1">
                      <Activity className="w-3 h-3" /> Process
                    </dt>
                    <dd className="font-medium text-slate-800 text-right">
                      {selectedConflict.process_id
                        ? `${selectedConflict.processName || selectedConflict.process_id} (${
                            selectedConflict.processCode || selectedConflict.process_id
                          })`
                        : 'N/A'}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2 py-1 border-b border-slate-100">
                    <dt className="text-slate-500">Expected vs Actual</dt>
                    <dd className="font-mono font-semibold text-slate-900">
                      {selectedConflict.required_value !== null &&
                      selectedConflict.required_value !== undefined
                        ? `Required ${selectedConflict.required_value} / Actual ${
                            selectedConflict.actual_value ?? 0
                          }`
                        : 'Not numeric / N/A'}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2 py-1 border-b border-slate-100">
                    <dt className="text-slate-500">Roster Run</dt>
                    <dd className="font-mono text-slate-800">
                      #{runDetail.roster_run_id} ({runDetail.mode}/{runDetail.status})
                    </dd>
                  </div>
                </dl>

                <button
                  type="button"
                  onClick={() => navigate(`/roster/${runDetail.roster_run_id}`)}
                  className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl bg-[#0D9488] text-white text-xs font-semibold hover:bg-teal-700 cursor-pointer"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  Inspect Run #{runDetail.roster_run_id} in Roster Workspace
                </button>
              </div>
            )}
          </div>

          {/* 6. Coverage Shortage Visualization & Operating Gap Breakdown */}
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Operating Coverage Shortages & Closed-Day Separation
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Quantifies headcount gaps strictly across operating slots; non-operating / closed
                  days are excluded from shortage totals.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-800 font-semibold">
                  Operating: {coverageGapAnalysis.metrics.operatingSlotsCount}
                </span>
                <span className="px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200 font-semibold">
                  Met: {coverageGapAnalysis.metrics.metSlotsCount}
                </span>
                <span
                  className={`px-2.5 py-1 rounded-lg border font-semibold ${
                    coverageGapAnalysis.metrics.understaffedSlotsCount > 0
                      ? 'bg-red-50 text-red-700 border-red-200'
                      : 'bg-slate-50 text-slate-600 border-slate-200'
                  }`}
                >
                  Understaffed: {coverageGapAnalysis.metrics.understaffedSlotsCount} (short{' '}
                  {coverageGapAnalysis.metrics.totalShortageHeadcount})
                </span>
                <button
                  type="button"
                  onClick={() => setShowClosedSlots((v) => !v)}
                  className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-medium cursor-pointer"
                >
                  Closed Slots: {coverageGapAnalysis.metrics.closedSlotsCount}{' '}
                  {showClosedSlots ? '(Hide)' : '(View)'}
                </button>
              </div>
            </div>

            {/* Brand x Process Shortage Summary Bars */}
            {coverageGapAnalysis.byBrandProcess.length === 0 ? (
              <div className="px-5 py-8 text-center text-xs text-slate-500">
                No understaffed operating coverage slots found for the active filters. Closed slots (
                {coverageGapAnalysis.metrics.closedSlotsCount}) are cleanly excluded.
              </div>
            ) : (
              <div className="p-5 space-y-5">
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                  {coverageGapAnalysis.byBrandProcess.map((bp) => {
                    const fulfillmentPct =
                      bp.totalRequiredMin > 0
                        ? Math.round((bp.totalAssigned / bp.totalRequiredMin) * 100)
                        : 100;
                    return (
                      <div
                        key={bp.key}
                        className="p-3.5 rounded-xl border border-red-200/80 bg-red-50/30 space-y-2"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="text-xs font-bold text-slate-900">{bp.brandLabel}</div>
                            <div className="text-[11px] text-slate-600">{bp.processLabel}</div>
                          </div>
                          <span className="px-2 py-0.5 rounded bg-red-100 text-red-800 text-[10px] font-bold font-mono shrink-0">
                            -{bp.totalShortageHeadcount} short
                          </span>
                        </div>
                        <div className="w-full h-2 rounded-full bg-red-100 overflow-hidden">
                          <div
                            className="h-full bg-teal-600 rounded-full"
                            style={{ width: `${Math.min(100, Math.max(0, fulfillmentPct))}%` }}
                          />
                        </div>
                        <div className="flex items-center justify-between text-[11px] text-slate-600 font-mono">
                          <span>
                            Assigned {bp.totalAssigned}/{bp.totalRequiredMin} ({fulfillmentPct}%)
                          </span>
                          <span>{bp.affectedDatesCount} date(s)</span>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Understaffed Operating Slots Detail Table */}
                <div className="overflow-x-auto border border-slate-200 rounded-xl">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                        <th className="py-2.5 px-4">Date</th>
                        <th className="py-2.5 px-4">Brand</th>
                        <th className="py-2.5 px-4">Process</th>
                        <th className="py-2.5 px-4">Required Staffing</th>
                        <th className="py-2.5 px-4">Assigned Headcount</th>
                        <th className="py-2.5 px-4">Shortage</th>
                        <th className="py-2.5 px-4">Assigned Employees</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {coverageGapAnalysis.shortageSlots.slice(0, 100).map((slot) => (
                        <tr
                          key={`${slot.brand_id}-${slot.process_id}-${slot.work_date}`}
                          className="hover:bg-red-50/40"
                        >
                          <td className="py-2 px-4 font-mono font-semibold text-slate-800 whitespace-nowrap">
                            {slot.work_date}
                          </td>
                          <td className="py-2 px-4">
                            {slot.brand_name}{' '}
                            <span className="text-[10px] font-mono text-slate-400">
                              {slot.brand_code}
                            </span>
                          </td>
                          <td className="py-2 px-4">
                            {slot.process_name}{' '}
                            <span className="text-[10px] font-mono text-slate-400">
                              {slot.process_code}
                            </span>
                          </td>
                          <td className="py-2 px-4 font-mono">
                            {slot.minimum_staff} (max {slot.maximum_staff ?? '∞'}) &middot;{' '}
                            {slot.required_hours_per_employee}h
                          </td>
                          <td className="py-2 px-4 font-mono font-semibold">{slot.assigned_staff}</td>
                          <td className="py-2 px-4 font-mono font-bold text-red-700">
                            -{slot.shortage_headcount}
                          </td>
                          <td className="py-2 px-4">
                            {slot.assigned_employee_ids.length === 0 ? (
                              <span className="text-slate-400 italic">None</span>
                            ) : (
                              slot.assigned_employee_ids
                                .map((eid) => lookups.employeesById[eid]?.employee_code || eid)
                                .join(', ')
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Separate Closed Non-Operating Slots Table (Toggleable) */}
            {showClosedSlots && coverageGapAnalysis.closedSlots.length > 0 && (
              <div className="px-5 pb-5 border-t border-slate-100 pt-4 space-y-2">
                <div className="text-xs font-bold text-slate-700">
                  Closed Non-Operating Slots ({coverageGapAnalysis.closedSlots.length} — Not counted
                  as shortages)
                </div>
                <div className="overflow-x-auto border border-slate-200 rounded-xl max-h-64 overflow-y-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                        <th className="py-2 px-3">Date</th>
                        <th className="py-2 px-3">Brand</th>
                        <th className="py-2 px-3">Process</th>
                        <th className="py-2 px-3">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {coverageGapAnalysis.closedSlots.slice(0, 100).map((slot) => (
                        <tr key={`closed-${slot.brand_id}-${slot.process_id}-${slot.work_date}`}>
                          <td className="py-1.5 px-3 font-mono">{slot.work_date}</td>
                          <td className="py-1.5 px-3">{slot.brand_name}</td>
                          <td className="py-1.5 px-3">{slot.process_name}</td>
                          <td className="py-1.5 px-3">
                            <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px] font-bold">
                              {slot.coverage_status} (Closed)
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
};
