import React from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { PlanningPeriodProvider } from './context/PlanningPeriodContext';
import { AppLayout } from './components/layout/AppLayout';
import { LoginPage } from './features/auth/LoginPage';
import { DashboardView } from './features/dashboard/DashboardView';
import { EmployeesView } from './features/employees/EmployeesView';
import { PodsView } from './features/pods/PodsView';
import { BrandsView } from './features/brands/BrandsView';
import { ProcessesView } from './features/processes/ProcessesView';
import { AssignmentsView } from './features/assignments/AssignmentsView';
import { QualificationsView } from './features/qualifications/QualificationsView';
import { UsersView } from './features/users/UsersView';

// Module 2 Scheduling Configuration Views
import { WorkingRulesView } from './features/scheduling/WorkingRulesView';
import { CoverageRequirementsView } from './features/scheduling/CoverageRequirementsView';
import { HolidaysView } from './features/scheduling/HolidaysView';
import { WeeklyOffPoliciesView } from './features/scheduling/WeeklyOffPoliciesView';
import { EmployeePreferencesView } from './features/scheduling/EmployeePreferencesView';
import { LeaveRequestsView } from './features/scheduling/LeaveRequestsView';
import { EmployeeAvailabilityView } from './features/scheduling/EmployeeAvailabilityView';
import { CompOffsView } from './features/scheduling/CompOffsView';
import { ShiftsView } from './features/scheduling/ShiftsView';
import { EmployeeCapacityView } from './features/scheduling/EmployeeCapacityView';
import { RosterWorkspaceView } from './features/roster/RosterWorkspaceView';
import { ConflictDashboardView } from './features/conflicts/ConflictDashboardView';

import { Loader2 } from 'lucide-react';

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex items-center justify-center font-sans">
        <div className="bg-white p-6 rounded-2xl border border-slate-200/80 shadow-md flex items-center space-x-3 text-slate-700">
          <Loader2 className="w-5 h-5 text-teal-600 animate-spin" />
          <span className="text-xs font-semibold">Verifying DataStraw session...</span>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <AppLayout>{children}</AppLayout>;
};

export default function App() {
  return (
    <AuthProvider>
      <PlanningPeriodProvider>
        <BrowserRouter>
        <Routes>
          {/* Public Login Page */}
          <Route path="/login" element={<LoginPage />} />

          {/* Module 0 & Module 1 Master Data Routes */}
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <DashboardView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/employees"
            element={
              <ProtectedRoute>
                <EmployeesView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/pods"
            element={
              <ProtectedRoute>
                <PodsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/brands"
            element={
              <ProtectedRoute>
                <BrandsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/processes"
            element={
              <ProtectedRoute>
                <ProcessesView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/assignments"
            element={
              <ProtectedRoute>
                <AssignmentsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/qualifications"
            element={
              <ProtectedRoute>
                <QualificationsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/users"
            element={
              <ProtectedRoute>
                <UsersView />
              </ProtectedRoute>
            }
          />

          {/* Module 2 Scheduling Configuration Routes */}
          <Route
            path="/working-rules"
            element={
              <ProtectedRoute>
                <WorkingRulesView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/coverage-requirements"
            element={
              <ProtectedRoute>
                <CoverageRequirementsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/holidays"
            element={
              <ProtectedRoute>
                <HolidaysView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/weekly-off-policies"
            element={
              <ProtectedRoute>
                <WeeklyOffPoliciesView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/employee-preferences"
            element={
              <ProtectedRoute>
                <EmployeePreferencesView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/leave-requests"
            element={
              <ProtectedRoute>
                <LeaveRequestsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/availability"
            element={
              <ProtectedRoute>
                <EmployeeAvailabilityView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/comp-offs"
            element={
              <ProtectedRoute>
                <CompOffsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/shifts"
            element={
              <ProtectedRoute>
                <ShiftsView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/employee-capacity"
            element={
              <ProtectedRoute>
                <EmployeeCapacityView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/roster"
            element={
              <ProtectedRoute>
                <RosterWorkspaceView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/roster/:runId"
            element={
              <ProtectedRoute>
                <RosterWorkspaceView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/conflicts"
            element={
              <ProtectedRoute>
                <ConflictDashboardView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/conflicts/:runId"
            element={
              <ProtectedRoute>
                <ConflictDashboardView />
              </ProtectedRoute>
            }
          />

          {/* Fallback & Root Redirects */}
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </BrowserRouter>
      </PlanningPeriodProvider>
    </AuthProvider>
  );
}
