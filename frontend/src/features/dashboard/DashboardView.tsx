import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Users,
  Layers,
  Building2,
  Activity,
  Table,
  Database,
  ArrowUpRight,
  ShieldCheck,
  CalendarRange,
  CheckCircle2,
  AlertCircle,
  RefreshCw,
  Sparkles,
  Zap,
} from 'lucide-react';
import { fetchHealth, fetchTableSummary, HealthData, TableSummaryData } from '../../api/client';

interface DashboardViewProps {
  onNavigate?: (tab: string) => void;
}

export const DashboardView: React.FC<DashboardViewProps> = ({ onNavigate }) => {
  const navigate = useNavigate();
  const [health, setHealth] = useState<HealthData | null>(null);
  const [summary, setSummary] = useState<TableSummaryData | null>(null);
  const [loading, setLoading] = useState(true);

  const handleNav = (tab: string) => {
    if (onNavigate) {
      onNavigate(tab);
    } else {
      navigate('/' + tab);
    }
  };

  const loadDashboard = async () => {
    setLoading(true);
    try {
      const [h, s] = await Promise.all([fetchHealth(), fetchTableSummary()]);
      setHealth(h);
      setSummary(s);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDashboard();
  }, []);

  return (
    <div className="space-y-8">
      {/* Welcome Banner */}
      <div className="bg-gradient-to-r from-[#111827] via-slate-900 to-[#0F172A] rounded-2xl p-6 sm:p-8 text-white shadow-lg border border-slate-800 relative overflow-hidden">
        <div className="relative z-10 max-w-3xl">
          <div className="inline-flex items-center space-x-2 text-xs font-semibold px-3 py-1 rounded-full bg-teal-500/10 text-teal-300 border border-teal-500/20 mb-3">
            <Sparkles className="w-3.5 h-3.5 text-teal-400" />
            <span>Master Data & Constraint Optimization Engine</span>
          </div>
          <h2 className="text-2xl sm:text-3xl font-extrabold tracking-tight">
            Welcome to DataStraw Roster OS
          </h2>
          <p className="text-slate-300 text-sm mt-2 leading-relaxed">
            Manage your workforce across 30 employees, 4 operational pods, and 20 D2C brands. 
            Configure working rules, minimum staffing requirements, and prepare for monthly roster optimization.
          </p>

          <div className="mt-6 flex flex-wrap gap-3">
            <button
              onClick={() => handleNav('employees')}
              className="inline-flex items-center space-x-2 px-4 py-2 rounded-xl bg-[#0D9488] hover:bg-teal-600 text-white text-xs font-semibold shadow-md shadow-teal-900/40 transition"
            >
              <Users className="w-4 h-4" />
              <span>Manage Employees</span>
            </button>
            <button
              onClick={() => handleNav('brands')}
              className="inline-flex items-center space-x-2 px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold border border-slate-700 transition"
            >
              <Building2 className="w-4 h-4" />
              <span>Review Brands</span>
            </button>
          </div>
        </div>

        {/* Decorative backdrop glow */}
        <div className="absolute right-0 top-0 bottom-0 w-96 bg-gradient-to-l from-teal-500/10 to-transparent pointer-events-none" />
      </div>

      {/* KPI Cards Grid */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
        <div 
          onClick={() => handleNav('employees')}
          className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-sm hover:shadow-md hover:border-slate-300 transition cursor-pointer group"
        >
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold uppercase tracking-wider">Employees</span>
            <Users className="w-4 h-4 text-indigo-600 group-hover:scale-110 transition" />
          </div>
          <div className="text-2xl font-extrabold text-[#111827] mt-2">
            {loading ? '...' : (health?.table_counts?.employees ?? 30)}
          </div>
          <p className="text-[11px] text-slate-500 mt-1">Across 4 Pods</p>
        </div>

        <div 
          onClick={() => handleNav('pods')}
          className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-sm hover:shadow-md hover:border-slate-300 transition cursor-pointer group"
        >
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold uppercase tracking-wider">Pods</span>
            <Layers className="w-4 h-4 text-violet-600 group-hover:scale-110 transition" />
          </div>
          <div className="text-2xl font-extrabold text-[#111827] mt-2">
            {loading ? '...' : (health?.table_counts?.pods ?? 4)}
          </div>
          <p className="text-[11px] text-slate-500 mt-1">Managed by Leads</p>
        </div>

        <div 
          onClick={() => handleNav('brands')}
          className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-sm hover:shadow-md hover:border-slate-300 transition cursor-pointer group"
        >
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold uppercase tracking-wider">Brands</span>
            <Building2 className="w-4 h-4 text-[#0D9488] group-hover:scale-110 transition" />
          </div>
          <div className="text-2xl font-extrabold text-[#111827] mt-2">
            {loading ? '...' : (health?.table_counts?.brands ?? 20)}
          </div>
          <p className="text-[11px] text-slate-500 mt-1">16 Single / 4 Multi</p>
        </div>

        <div 
          onClick={() => handleNav('processes')}
          className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-sm hover:shadow-md hover:border-slate-300 transition cursor-pointer group"
        >
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold uppercase tracking-wider">Processes</span>
            <Activity className="w-4 h-4 text-amber-600 group-hover:scale-110 transition" />
          </div>
          <div className="text-2xl font-extrabold text-[#111827] mt-2">
            {loading ? '...' : (health?.table_counts?.processes ?? 4)}
          </div>
          <p className="text-[11px] text-slate-500 mt-1">CS, ACC, NDR, RET</p>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-sm transition">
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold uppercase tracking-wider">Assignments</span>
            <Table className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-extrabold text-[#111827] mt-2">
            {loading ? '...' : (health?.table_counts?.employee_assignments ?? 168)}
          </div>
          <p className="text-[11px] text-slate-500 mt-1">Primary & Backup</p>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-sm transition">
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold uppercase tracking-wider">Database</span>
            <Database className="w-4 h-4 text-[#2563EB]" />
          </div>
          <div className="text-2xl font-extrabold text-[#111827] mt-2">
            {loading ? '...' : (summary?.total_tables ?? 22)}
          </div>
          <p className="text-[11px] text-emerald-600 font-semibold mt-1">100% PostgreSQL</p>
        </div>
      </div>

      {/* Database Inventory Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="p-5 border-b border-slate-100 flex items-center justify-between">
          <div>
            <h3 className="font-bold text-[#111827] text-base">Live PostgreSQL Schema Inventory</h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Exact table records verified directly from <code className="text-teal-700 bg-teal-50 px-1 py-0.5 rounded">datastraw_roster</code> database.
            </p>
          </div>
          <button
            onClick={loadDashboard}
            disabled={loading}
            className="flex items-center space-x-1.5 text-xs text-slate-600 hover:text-slate-900 bg-slate-50 hover:bg-slate-100 px-3 py-1.5 rounded-lg border border-slate-200 transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Refresh Counts</span>
          </button>
        </div>

        <div className="p-5 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
          {summary && Object.entries(summary.counts).map(([tbl, count]) => {
            const isRuntime = tbl.startsWith('roster_');
            return (
              <div key={tbl} className="bg-slate-50/70 p-3.5 rounded-xl border border-slate-200/80 flex items-center justify-between">
                <div>
                  <span className="font-mono text-xs text-slate-800 font-semibold block">{tbl}</span>
                  <span className="text-[11px] text-slate-500">
                    {isRuntime ? 'Runtime Table' : 'Master Table'}
                  </span>
                </div>
                <span className={`text-xs font-bold px-2 py-0.5 rounded-full ${
                  count > 0 
                    ? 'bg-teal-50 text-teal-700 border border-teal-200' 
                    : 'bg-slate-200 text-slate-600'
                }`}>
                  {count} rows
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

