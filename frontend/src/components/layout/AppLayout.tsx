import React, { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  LayoutDashboard,
  Users,
  Layers,
  Building2,
  Activity,
  Briefcase,
  Award,
  Calendar,
  CalendarDays,
  Clock,
  CalendarRange,
  AlertTriangle,
  CheckSquare,
  BarChart3,
  Settings,
  ChevronLeft,
  ChevronRight,
  ShieldCheck,
  ShieldAlert,
  LogOut,
  User,
  Heart,
  Gauge,
  CalendarCheck
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { PlanningPeriodSelector } from './PlanningPeriodSelector';

interface NavItem {
  id: string;
  path: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  badge?: string;
  planned?: string;
}

interface NavGroup {
  section: string;
  items: NavItem[];
}

interface AppLayoutProps {
  children: React.ReactNode;
}

export const AppLayout: React.FC<AppLayoutProps> = ({ children }) => {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { user, isAdmin, isReadOnly, logout } = useAuth();

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  const navigationItems: NavGroup[] = [
    {
      section: 'Overview',
      items: [
        { id: 'dashboard', path: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
      ],
    },
    {
      section: 'Master Data',
      items: [
        { id: 'employees', path: '/employees', label: 'Employees', icon: Users, badge: '30' },
        { id: 'pods', path: '/pods', label: 'Pods', icon: Layers, badge: '4' },
        { id: 'brands', path: '/brands', label: 'Brands', icon: Building2, badge: '20' },
        { id: 'processes', path: '/processes', label: 'Processes', icon: Activity, badge: '4' },
        { id: 'assignments', path: '/assignments', label: 'Assignments', icon: Briefcase, badge: '168' },
        { id: 'qualifications', path: '/qualifications', label: 'Qualifications', icon: Award, badge: '96' },
      ],
    },
    {
      section: 'Scheduling Configuration',
      items: [
        { id: 'working-rules', path: '/working-rules', label: 'Working Rules', icon: Activity, badge: '80' },
        { id: 'coverage-requirements', path: '/coverage-requirements', label: 'Coverage Rules', icon: Users, badge: '80' },
        { id: 'holidays', path: '/holidays', label: 'Public Holidays', icon: CalendarDays, badge: '3' },
        { id: 'weekly-off-policies', path: '/weekly-off-policies', label: 'Weekly-Off Policies', icon: Calendar, badge: '30' },
        { id: 'employee-preferences', path: '/employee-preferences', label: 'Preferences', icon: Heart, badge: '30' },
        { id: 'leave-requests', path: '/leave-requests', label: 'Leave Requests', icon: Clock, badge: '3' },
        { id: 'availability', path: '/availability', label: 'Availability', icon: CalendarCheck, badge: '2' },
        { id: 'comp-offs', path: '/comp-offs', label: 'Comp-Offs', icon: Award, badge: '1' },
        { id: 'shifts', path: '/shifts', label: 'Shift Catalog', icon: Clock, badge: '3' },
        { id: 'employee-capacity', path: '/employee-capacity', label: 'Capacity Limits', icon: Gauge, badge: '30' },
      ],
    },
    {
      section: 'Roster Engine',
      items: [
        { id: 'roster', path: '/roster', label: 'Roster Workspace', icon: CalendarRange },
        { id: 'conflicts', path: '/conflicts', label: 'Conflict Dashboard', icon: AlertTriangle },
        { id: 'approvals', path: '/approvals', label: 'Review & Approvals', icon: CheckSquare, planned: 'Mod 7' },
      ],
    },
    {
      section: 'Analytics & Admin',
      items: [
        { id: 'reports', path: '/reports', label: 'Reports & Export', icon: BarChart3, planned: 'Mod 8' },
        ...(isAdmin ? [{ id: 'users', path: '/users', label: 'User & RBAC', icon: ShieldCheck }] : []),
        { id: 'settings', path: '/settings', label: 'Settings', icon: Settings },
      ],
    },
  ];

  const getPageTitle = () => {
    const p = location.pathname;
    if (p.includes('/dashboard')) return { title: 'Operations Dashboard', subtitle: 'System overview and live PostgreSQL data inventory' };
    if (p.includes('/employees')) return { title: 'Employee Directory', subtitle: 'Manage 30 employees, pod memberships, capacity, and qualifications' };
    if (p.includes('/pods')) return { title: 'Operational Pods', subtitle: 'Manage 4 operational pods, pod leads, and team rosters' };
    if (p.includes('/brands')) return { title: 'Client Brands', subtitle: 'Manage 20 D2C brands, staffing classifications, and resource allocations' };
    if (p.includes('/processes')) return { title: 'Operational Processes', subtitle: 'Standard process catalog: Customer Support, ACC, NDR, Retention' };
    if (p.includes('/assignments')) return { title: 'Resource Allocations', subtitle: 'Direct search & management of 168 Primary & Backup brand assignments' };
    if (p.includes('/qualifications')) return { title: 'Process Qualifications', subtitle: 'Direct search & management of 96 employee proficiency records' };
    if (p.includes('/holidays')) return { title: 'Holiday Management', subtitle: 'Dynamic multi-region holiday calendar loaded from PostgreSQL' };
    if (p.includes('/working-rules')) return { title: 'Process Working Rules', subtitle: 'Manage brand & process operating weekdays and public holiday policies' };
    if (p.includes('/coverage-requirements')) return { title: 'Coverage Requirements', subtitle: 'Manage minimum and maximum staffing headcount and required hours' };
    if (p.includes('/weekly-off-policies')) return { title: 'Weekly-Off Policies', subtitle: 'Employee weekly rest quotas, flexible rotations, and designated fixed days' };
    if (p.includes('/employee-preferences')) return { title: 'Employee Preferences', subtitle: 'Soft constraints, shift/weekday preferences, and optimization weights' };
    if (p.includes('/leave-requests')) return { title: 'Leave Management', subtitle: 'Employee planned, sick, and emergency leaves with manager approval controls' };
    if (p.includes('/availability')) return { title: 'Employee Availability', subtitle: 'Date-specific employee availability, training blocks, and unavailability records' };
    if (p.includes('/comp-offs')) return { title: 'Comp-Off Ledger', subtitle: 'Compensatory off ledger earned from holiday or extra shifts' };
    if (p.includes('/shifts')) return { title: 'Shift Management', subtitle: 'Operating shifts catalog, overnight durations, and break configurations' };
    if (p.includes('/employee-capacity')) return { title: 'Employee Capacity Management', subtitle: 'Daily & weekly hour thresholds, rest rules, and configuration audit' };
    if (p.startsWith('/roster')) return { title: 'Roster Workspace', subtitle: 'Company, pod, brand, process, and employee monthly roster explorer' };
    if (p.startsWith('/conflicts')) return { title: 'Conflict Dashboard', subtitle: 'Scheduling violations, unresolved conflicts, and operating coverage shortages' };
    if (p.includes('/users')) return { title: 'User & RBAC Administration', subtitle: 'Manage application users, credentials, and roles (ADMIN only)' };
    return { title: 'DataStraw Operations', subtitle: 'Smart Roster Management System' };
  };

  const headerInfo = getPageTitle();

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-800 flex font-sans antialiased">
      {/* Sidebar - Deep Navy #111827 */}
      <aside
        className={`bg-[#111827] text-slate-300 flex flex-col transition-all duration-300 z-30 select-none ${collapsed ? 'w-20' : 'w-64'
          } shrink-0 border-r border-slate-800 shadow-xl fixed inset-y-0 left-0`}
      >
        {/* Brand Header */}
        <div className="h-16 flex items-center justify-between px-4 border-b border-slate-800/80 bg-slate-950/40">
          {!collapsed && (
            <div className="flex items-center space-x-3 overflow-hidden cursor-pointer" onClick={() => navigate('/dashboard')}>
              <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-[#0D9488] to-[#2563EB] flex items-center justify-center shadow-lg shadow-teal-500/20 shrink-0">
                <CalendarRange className="w-5 h-5 text-white" />
              </div>
              <div className="truncate">
                <span className="font-bold text-white text-base tracking-tight block">DataStraw</span>
                <span className="text-[10px] text-teal-400 font-medium tracking-wide block uppercase">Smart Roster OS</span>
              </div>
            </div>
          )}
          {collapsed && (
            <div className="w-9 h-9 mx-auto rounded-xl bg-gradient-to-tr from-[#0D9488] to-[#2563EB] flex items-center justify-center shadow-lg cursor-pointer" onClick={() => navigate('/dashboard')}>
              <CalendarRange className="w-5 h-5 text-white" />
            </div>
          )}
          <button
            onClick={() => setCollapsed(!collapsed)}
            className="text-slate-400 hover:text-white p-1.5 rounded-lg hover:bg-slate-800 transition"
            title={collapsed ? 'Expand Sidebar' : 'Collapse Sidebar'}
          >
            {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
          </button>
        </div>

        {/* Navigation List */}
        <div className="flex-1 overflow-y-auto px-3 py-4 space-y-5">
          {navigationItems.map((group, gIdx) => (
            <div key={gIdx} className="space-y-1">
              {!collapsed && (
                <div className="px-3 text-[10px] font-semibold text-slate-500 uppercase tracking-wider mb-1.5">
                  {group.section}
                </div>
              )}
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive =
                  item.path === '/roster'
                    ? location.pathname === '/roster' || location.pathname.startsWith('/roster/')
                    : item.path === '/conflicts'
                      ? location.pathname === '/conflicts' || location.pathname.startsWith('/conflicts/')
                      : location.pathname === item.path;
                return (
                  <button
                    key={item.id}
                    onClick={() => navigate(item.path)}
                    className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-xs font-medium transition group cursor-pointer ${isActive
                      ? 'bg-[#0D9488] text-white shadow-md shadow-teal-900/30 font-semibold'
                      : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/60'
                      }`}
                    title={collapsed ? item.label : undefined}
                  >
                    <div className="flex items-center space-x-3">
                      <Icon className={`w-4 h-4 shrink-0 ${isActive ? 'text-white' : 'text-slate-400 group-hover:text-slate-200'}`} />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </div>

                    {!collapsed && item.badge && (
                      <span className={`text-[10px] px-1.5 py-0.5 rounded-md font-semibold ${isActive ? 'bg-white/20 text-white' : 'bg-slate-800 text-slate-400'
                        }`}>
                        {item.badge}
                      </span>
                    )}

                    {!collapsed && item.planned && (
                      <span className="text-[9px] px-1.5 py-0.2 rounded font-medium bg-slate-800/80 text-teal-400 border border-teal-500/20">
                        {item.planned}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </div>

        {/* User Card in Sidebar Bottom */}
        <div className="p-3 border-t border-slate-800/80 bg-slate-950/40">
          <div className="flex items-center justify-between p-2 rounded-xl bg-slate-900/60">
            <div className="flex items-center space-x-2.5 overflow-hidden">
              <div className="w-8 h-8 rounded-lg bg-teal-500/20 text-teal-400 flex items-center justify-center font-bold text-xs shrink-0 border border-teal-500/30">
                {user?.username ? user.username.slice(0, 2).toUpperCase() : 'US'}
              </div>
              {!collapsed && (
                <div className="truncate">
                  <span className="text-xs font-semibold text-white block truncate">{user?.username}</span>
                  <span className="text-[10px] text-teal-400 font-mono block truncate">{user?.role}</span>
                </div>
              )}
            </div>
            {!collapsed && (
              <button
                onClick={handleLogout}
                className="text-slate-400 hover:text-red-400 p-1.5 rounded-lg hover:bg-slate-800 transition cursor-pointer"
                title="Sign Out"
              >
                <LogOut className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>
      </aside>

      {/* Main Layout Area */}
      <div className={`flex-1 flex flex-col min-h-screen transition-all duration-300 ${collapsed ? 'pl-20' : 'pl-64'}`}>
        {/* Top Navbar */}
        <header className="h-16 bg-white border-b border-slate-200 px-6 flex items-center justify-between sticky top-0 z-20 shadow-sm">
          <div>
            <h1 className="text-lg font-bold text-[#111827] tracking-tight">{headerInfo.title}</h1>
            <p className="text-xs text-slate-500 hidden sm:block">{headerInfo.subtitle}</p>
          </div>

          <div className="flex items-center space-x-4">
            {/* Prominent Read Only Badge for POD_LEAD */}
            {isReadOnly && (
              <div className="flex items-center space-x-1.5 px-3 py-1.5 rounded-full bg-amber-50 text-amber-800 border border-amber-300 font-bold text-xs shadow-xs">
                <ShieldAlert className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                <span>READ ONLY MODE</span>
              </div>
            )}

            {/* Live DB Indicator */}
            <div className="flex items-center space-x-2 text-xs px-3 py-1.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 font-medium">
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
              </span>
              <span>PostgreSQL Live</span>
            </div>

            {/* Dynamic Planning Period Selector */}
            <PlanningPeriodSelector />

            <div className="h-5 w-px bg-slate-200 hidden sm:block" />

            {/* User Profile Badge */}
            <div className="flex items-center space-x-2 text-xs font-semibold px-3 py-1.5 rounded-lg bg-slate-100 text-slate-700">
              <User className="w-3.5 h-3.5 text-teal-600" />
              <span>{user?.username}</span>
              <span className={`text-[10px] px-1.5 py-0.5 rounded-md font-bold uppercase ${user?.role === 'ADMIN'
                ? 'bg-purple-100 text-purple-800'
                : user?.role === 'OPERATIONS_MANAGER'
                  ? 'bg-blue-100 text-blue-800'
                  : 'bg-emerald-100 text-emerald-800'
                }`}>
                {user?.role}
              </span>
            </div>

            {/* Header Sign Out Button */}
            <button
              onClick={handleLogout}
              className="flex items-center space-x-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-red-50 hover:text-red-700 text-slate-600 transition cursor-pointer"
              title="Sign Out of DataStraw"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Sign Out</span>
            </button>
          </div>
        </header>

        {/* View Body */}
        <main className="flex-1 p-6 md:p-8 max-w-7xl w-full mx-auto">
          {children}
        </main>

        {/* Footer */}
        <footer className="border-t border-slate-200 py-4 px-6 text-center text-xs text-slate-400 bg-white">
          DataStraw Smart Roster Management System &copy; 2026. Built with FastAPI, PostgreSQL & React.
        </footer>
      </div>
    </div>
  );
};
