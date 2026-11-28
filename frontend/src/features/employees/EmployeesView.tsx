import React, { useState, useEffect } from 'react';
import {
  Users,
  Search,
  Filter,
  Plus,
  Edit2,
  Eye,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Clock,
  Briefcase,
  ShieldAlert,
  ChevronRight,
  X,
  Award,
  Layers
} from 'lucide-react';
import {
  fetchEmployees,
  fetchEmployeeDetail,
  createEmployee,
  updateEmployee,
  patchEmployeeStatus,
  fetchPods,
  fetchProcesses,
  fetchBrands,
  createQualification,
  deleteQualification,
  createAssignment,
  deleteAssignment,
  Employee,
  EmployeeDetail,
  Pod,
  Process,
  Brand
} from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const EmployeesView: React.FC = () => {
  const { canWrite } = useAuth();
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [total, setTotal] = useState(0);
  const [pods, setPods] = useState<Pod[]>([]);
  const [processes, setProcesses] = useState<Process[]>([]);
  const [brands, setBrands] = useState<Brand[]>([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [search, setSearch] = useState('');
  const [podFilter, setPodFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [skip, setSkip] = useState(0);
  const limit = 15;

  // Modals & Drawers
  const [selectedEmployee, setSelectedEmployee] = useState<EmployeeDetail | null>(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [editingEmployee, setEditingEmployee] = useState<Employee | null>(null);

  // Form states
  const [formData, setFormData] = useState({
    employee_code: '',
    first_name: '',
    last_name: '',
    email: '',
    pod_id: '',
    employment_status: 'ACTIVE',
    employment_type: 'FULL_TIME',
    daily_capacity_hours: 8,
    weekly_capacity_hours: 48,
    hire_date: '2026-01-01',
    notes: '',
  });

  // Inline assignment / qualification form states
  const [showAddQual, setShowAddQual] = useState(false);
  const [newQualProcessId, setNewQualProcessId] = useState('');
  const [newQualProficiency, setNewQualProficiency] = useState('INTERMEDIATE');

  const [showAddAsg, setShowAddAsg] = useState(false);
  const [newAsgBrandId, setNewAsgBrandId] = useState('');
  const [newAsgProcessId, setNewAsgProcessId] = useState('');
  const [newAsgType, setNewAsgType] = useState('PRIMARY');
  const [newAsgPriority, setNewAsgPriority] = useState(1);
  const [newAsgFrom, setNewAsgFrom] = useState('2026-12-01');

  const [formError, setFormError] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const [empRes, podList, procList, brandList] = await Promise.all([
        fetchEmployees({
          search: search || undefined,
          pod_id: podFilter || undefined,
          status: statusFilter || undefined,
          skip,
          limit,
        }),
        fetchPods(),
        fetchProcesses(),
        fetchBrands({ limit: 100 }),
      ]);
      setEmployees(empRes.items);
      setTotal(empRes.total);
      setPods(podList);
      setProcesses(procList);
      setBrands(brandList.items);
    } catch (err: any) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [search, podFilter, statusFilter, skip]);

  const handleOpenDetail = async (empId: string) => {
    try {
      const detail = await fetchEmployeeDetail(empId);
      setSelectedEmployee(detail);
      setIsDetailOpen(true);
    } catch (err) {
      console.error(err);
    }
  };

  const handleOpenEdit = (emp: Employee) => {
    setEditingEmployee(emp);
    setFormData({
      employee_code: emp.employee_code,
      first_name: emp.first_name,
      last_name: emp.last_name || '',
      email: emp.email,
      pod_id: emp.pod_id || '',
      employment_status: emp.employment_status,
      employment_type: emp.employment_type,
      daily_capacity_hours: emp.daily_capacity_hours,
      weekly_capacity_hours: emp.weekly_capacity_hours,
      hire_date: emp.hire_date || '2026-01-01',
      notes: emp.notes || '',
    });
    setFormError(null);
    setIsEditModalOpen(true);
  };

  const handleSaveEmployee = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionLoading(true);
    setFormError(null);
    try {
      if (editingEmployee) {
        await updateEmployee(editingEmployee.employee_id, formData);
        setIsEditModalOpen(false);
      } else {
        await createEmployee(formData);
        setIsAddModalOpen(false);
      }
      loadData();
    } catch (err: any) {
      setFormError(err.response?.data?.detail || err.message || 'Operation failed');
    } finally {
      setActionLoading(false);
    }
  };

  const handleAddQualification = async () => {
    if (!selectedEmployee || !newQualProcessId) return;
    try {
      await createQualification({
        employee_id: selectedEmployee.employee_id,
        process_id: newQualProcessId,
        proficiency_level: newQualProficiency,
        is_active: true,
      });
      setShowAddQual(false);
      handleOpenDetail(selectedEmployee.employee_id);
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to add qualification');
    }
  };

  const handleDeleteQualification = async (qualId: string) => {
    if (!selectedEmployee || !confirm('Remove this qualification?')) return;
    try {
      await deleteQualification(qualId);
      handleOpenDetail(selectedEmployee.employee_id);
    } catch (err) {
      console.error(err);
    }
  };

  const handleAddAssignment = async () => {
    if (!selectedEmployee || !newAsgBrandId || !newAsgProcessId) return;
    try {
      await createAssignment({
        employee_id: selectedEmployee.employee_id,
        brand_id: newAsgBrandId,
        process_id: newAsgProcessId,
        assignment_type: newAsgType,
        priority: newAsgPriority,
        valid_from: newAsgFrom,
        is_active: true,
      });
      setShowAddAsg(false);
      handleOpenDetail(selectedEmployee.employee_id);
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to add assignment');
    }
  };

  const handleDeleteAssignment = async (asgId: string) => {
    if (!selectedEmployee || !confirm('Remove this assignment?')) return;
    try {
      await deleteAssignment(asgId);
      handleOpenDetail(selectedEmployee.employee_id);
    } catch (err) {
      console.error(err);
    }
  };

  return (
    <div className="space-y-6">
      {/* Top Filter Bar */}
      <div className="bg-white p-4 sm:p-5 rounded-2xl border border-slate-200 shadow-sm flex flex-col sm:flex-row justify-between items-stretch sm:items-center gap-4">
        <div className="flex flex-1 flex-wrap items-center gap-3">
          {/* Search Input */}
          <div className="relative min-w-[240px] flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              placeholder="Search by name, email, code..."
              value={search}
              onChange={(e) => { setSearch(e.target.value); setSkip(0); }}
              className="w-full text-xs bg-slate-50 border border-slate-200 rounded-xl pl-9 pr-3 py-2 text-slate-800 placeholder-slate-400 focus:outline-none focus:border-teal-500 focus:bg-white transition"
            />
          </div>

          {/* Pod Filter */}
          <select
            value={podFilter}
            onChange={(e) => { setPodFilter(e.target.value); setSkip(0); }}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-slate-700 focus:outline-none focus:border-teal-500"
          >
            <option value="">All Pods</option>
            {pods.map(p => (
              <option key={p.pod_id} value={p.pod_id}>{p.pod_name}</option>
            ))}
          </select>

          {/* Status Filter */}
          <select
            value={statusFilter}
            onChange={(e) => { setStatusFilter(e.target.value); setSkip(0); }}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-slate-700 focus:outline-none focus:border-teal-500"
          >
            <option value="">All Statuses</option>
            <option value="ACTIVE">Active</option>
            <option value="INACTIVE">Inactive</option>
            <option value="ON_NOTICE">On Notice</option>
          </select>
        </div>

        {/* Add Employee Button (Protected: ADMIN & OPERATIONS_MANAGER only) */}
        {canWrite && (
          <button
            onClick={() => {
              setEditingEmployee(null);
              setFormData({
                employee_code: `EMP-${String(total + 1).padStart(3, '0')}`,
                first_name: '',
                last_name: '',
                email: '',
                pod_id: pods[0]?.pod_id || '',
                employment_status: 'ACTIVE',
                employment_type: 'FULL_TIME',
                daily_capacity_hours: 8,
                weekly_capacity_hours: 48,
                hire_date: '2026-01-01',
                notes: '',
              });
              setFormError(null);
              setIsAddModalOpen(true);
            }}
            className="inline-flex items-center justify-center space-x-2 px-4 py-2 rounded-xl bg-[#0D9488] hover:bg-teal-700 text-white text-xs font-semibold shadow-sm transition shrink-0"
          >
            <Plus className="w-4 h-4" />
            <span>Add Employee</span>
          </button>
        )}
      </div>

      {/* Employees Table Card */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50/80 text-slate-500 font-semibold uppercase tracking-wider border-b border-slate-200">
              <tr>
                <th className="py-3 px-4">Code</th>
                <th className="py-3 px-4">Employee Name</th>
                <th className="py-3 px-4">Email</th>
                <th className="py-3 px-4">Pod</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3 px-4">Capacity</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={7} className="text-center py-10 text-slate-400">
                    Loading employees from PostgreSQL...
                  </td>
                </tr>
              ) : employees.length === 0 ? (
                <tr>
                  <td colSpan={7} className="text-center py-10 text-slate-400">
                    No employees matching the search filters.
                  </td>
                </tr>
              ) : (
                employees.map((emp) => (
                  <tr key={emp.employee_id} className="hover:bg-slate-50/60 transition group">
                    <td className="py-3.5 px-4 font-mono font-bold text-teal-700">
                      {emp.employee_code}
                    </td>
                    <td className="py-3.5 px-4 font-semibold text-[#111827]">
                      {emp.first_name} {emp.last_name || ''}
                    </td>
                    <td className="py-3.5 px-4 text-slate-500">{emp.email}</td>
                    <td className="py-3.5 px-4">
                      {emp.pod_name ? (
                        <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 font-medium text-[11px] border border-slate-200">
                          {emp.pod_name}
                        </span>
                      ) : (
                        <span className="text-slate-400 italic text-[11px]">Unassigned</span>
                      )}
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold tracking-wide uppercase border ${
                        emp.employment_status === 'ACTIVE'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : emp.employment_status === 'ON_NOTICE'
                          ? 'bg-amber-50 text-amber-700 border-amber-200'
                          : 'bg-slate-100 text-slate-500 border-slate-200'
                      }`}>
                        {emp.employment_status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-slate-600 font-medium">
                      {emp.daily_capacity_hours}h / day &bull; {emp.weekly_capacity_hours}h / wk
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      <div className="flex items-center justify-end space-x-1.5">
                        <button
                          onClick={() => handleOpenDetail(emp.employee_id)}
                          className="p-1.5 rounded-lg text-slate-500 hover:text-teal-700 hover:bg-teal-50 transition"
                          title="View Details"
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                        {canWrite && (
                          <button
                            onClick={() => handleOpenEdit(emp)}
                            className="p-1.5 rounded-lg text-slate-500 hover:text-blue-700 hover:bg-blue-50 transition"
                            title="Edit Employee"
                          >
                            <Edit2 className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination Footer */}
        <div className="p-4 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500 bg-slate-50/50">
          <span>
            Showing <strong>{employees.length}</strong> of <strong>{total}</strong> employees
          </span>
          <div className="flex items-center space-x-2">
            <button
              onClick={() => setSkip(Math.max(0, skip - limit))}
              disabled={skip === 0}
              className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 disabled:opacity-40 hover:bg-slate-100 transition"
            >
              Previous
            </button>
            <button
              onClick={() => setSkip(skip + limit)}
              disabled={skip + limit >= total}
              className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 disabled:opacity-40 hover:bg-slate-100 transition"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {/* Employee Detail Slide-over Drawer */}
      {isDetailOpen && selectedEmployee && (
        <div className="fixed inset-0 z-50 overflow-hidden flex justify-end bg-slate-900/50 backdrop-blur-xs">
          <div className="w-full max-w-xl bg-white h-full shadow-2xl flex flex-col animate-in slide-in-from-right duration-200">
            {/* Drawer Header */}
            <div className="p-6 border-b border-slate-200 flex items-center justify-between bg-slate-50/80">
              <div className="flex items-center space-x-3">
                <div className="w-10 h-10 rounded-xl bg-teal-600 text-white flex items-center justify-center font-bold text-base shadow-md">
                  {selectedEmployee.first_name[0]}
                </div>
                <div>
                  <h3 className="font-bold text-[#111827] text-base">
                    {selectedEmployee.first_name} {selectedEmployee.last_name || ''}
                  </h3>
                  <span className="font-mono text-xs text-teal-700 font-medium">
                    {selectedEmployee.employee_code} &bull; {selectedEmployee.email}
                  </span>
                </div>
              </div>
              <button
                onClick={() => setIsDetailOpen(false)}
                className="p-2 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-200/60 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Drawer Content */}
            <div className="flex-1 overflow-y-auto p-6 space-y-6">
              {/* Profile Overview Card */}
              <div className="bg-slate-50 p-4 rounded-xl border border-slate-200 grid grid-cols-2 gap-3 text-xs">
                <div>
                  <span className="text-slate-400 block font-medium">Pod</span>
                  <span className="font-semibold text-slate-800">{selectedEmployee.pod_name || 'Unassigned'}</span>
                </div>
                <div>
                  <span className="text-slate-400 block font-medium">Status</span>
                  <span className="font-semibold text-emerald-700">{selectedEmployee.employment_status}</span>
                </div>
                <div>
                  <span className="text-slate-400 block font-medium">Daily Capacity</span>
                  <span className="font-semibold text-slate-800">{selectedEmployee.daily_capacity_hours} Hours</span>
                </div>
                <div>
                  <span className="text-slate-400 block font-medium">Weekly Capacity</span>
                  <span className="font-semibold text-slate-800">{selectedEmployee.weekly_capacity_hours} Hours</span>
                </div>
              </div>

              {/* Qualifications Section */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h4 className="font-bold text-xs uppercase tracking-wider text-slate-600 flex items-center space-x-2">
                    <Award className="w-4 h-4 text-amber-500" />
                    <span>Process Qualifications ({selectedEmployee.qualifications.length})</span>
                  </h4>
                  {canWrite && (
                    <button
                      onClick={() => setShowAddQual(!showAddQual)}
                      className="text-xs text-teal-600 hover:text-teal-700 font-semibold"
                    >
                      + Add Qualification
                    </button>
                  )}
                </div>

                {showAddQual && (
                  <div className="p-3 bg-slate-50 rounded-xl border border-teal-200 space-y-2">
                    <div className="grid grid-cols-2 gap-2 text-xs">
                      <select
                        value={newQualProcessId}
                        onChange={(e) => setNewQualProcessId(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg p-1.5"
                      >
                        <option value="">Select Process...</option>
                        {processes.map(p => (
                          <option key={p.process_id} value={p.process_id}>{p.process_name} ({p.process_code})</option>
                        ))}
                      </select>
                      <select
                        value={newQualProficiency}
                        onChange={(e) => setNewQualProficiency(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg p-1.5"
                      >
                        <option value="BEGINNER">Beginner</option>
                        <option value="INTERMEDIATE">Intermediate</option>
                        <option value="ADVANCED">Advanced</option>
                      </select>
                    </div>
                    <div className="flex justify-end space-x-2">
                      <button onClick={() => setShowAddQual(false)} className="text-xs text-slate-500 px-2 py-1">Cancel</button>
                      <button onClick={handleAddQualification} className="text-xs bg-teal-600 text-white px-3 py-1 rounded-lg">Save</button>
                    </div>
                  </div>
                )}

                <div className="space-y-2">
                  {selectedEmployee.qualifications.map(q => (
                    <div key={q.qualification_id} className="p-3 rounded-xl bg-white border border-slate-200 flex items-center justify-between text-xs">
                      <div>
                        <span className="font-bold text-[#111827]">{q.process_name}</span>
                        <span className="font-mono text-[11px] text-slate-400 ml-2">({q.process_code})</span>
                        <div className="mt-1">
                          <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 text-[10px] font-semibold">
                            {q.proficiency_level}
                          </span>
                        </div>
                      </div>
                      {canWrite && (
                        <button onClick={() => handleDeleteQualification(q.qualification_id)} className="text-slate-400 hover:text-red-600 p-1">
                          <X className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {/* Brand Assignments Section */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h4 className="font-bold text-xs uppercase tracking-wider text-slate-600 flex items-center space-x-2">
                    <Briefcase className="w-4 h-4 text-blue-500" />
                    <span>Brand & Process Allocations ({selectedEmployee.assignments.length})</span>
                  </h4>
                  {canWrite && (
                    <button
                      onClick={() => setShowAddAsg(!showAddAsg)}
                      className="text-xs text-teal-600 hover:text-teal-700 font-semibold"
                    >
                      + Add Assignment
                    </button>
                  )}
                </div>

                {showAddAsg && (
                  <div className="p-3 bg-slate-50 rounded-xl border border-teal-200 space-y-2 text-xs">
                    <div className="grid grid-cols-2 gap-2">
                      <select
                        value={newAsgBrandId}
                        onChange={(e) => setNewAsgBrandId(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg p-1.5"
                      >
                        <option value="">Select Brand...</option>
                        {brands.map(b => (
                          <option key={b.brand_id} value={b.brand_id}>{b.brand_name}</option>
                        ))}
                      </select>
                      <select
                        value={newAsgProcessId}
                        onChange={(e) => setNewAsgProcessId(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg p-1.5"
                      >
                        <option value="">Select Process...</option>
                        {processes.map(p => (
                          <option key={p.process_id} value={p.process_id}>{p.process_name}</option>
                        ))}
                      </select>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <select
                        value={newAsgType}
                        onChange={(e) => setNewAsgType(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg p-1.5"
                      >
                        <option value="PRIMARY">PRIMARY</option>
                        <option value="BACKUP">BACKUP</option>
                        <option value="TEMPORARY">TEMPORARY</option>
                      </select>
                      <input
                        type="date"
                        value={newAsgFrom}
                        onChange={(e) => setNewAsgFrom(e.target.value)}
                        className="bg-white border border-slate-200 rounded-lg p-1.5"
                      />
                    </div>
                    <div className="flex justify-end space-x-2">
                      <button onClick={() => setShowAddAsg(false)} className="text-xs text-slate-500 px-2 py-1">Cancel</button>
                      <button onClick={handleAddAssignment} className="text-xs bg-teal-600 text-white px-3 py-1 rounded-lg">Save</button>
                    </div>
                  </div>
                )}

                <div className="space-y-2">
                  {selectedEmployee.assignments.map(a => (
                    <div key={a.assignment_id} className="p-3 rounded-xl bg-white border border-slate-200 flex items-center justify-between text-xs">
                      <div>
                        <div className="flex items-center space-x-2">
                          <span className="font-bold text-[#111827]">{a.brand_name}</span>
                          <span className="font-mono text-[11px] text-teal-700">&bull; {a.process_code}</span>
                        </div>
                        <div className="flex items-center space-x-2 mt-1">
                          <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                            a.assignment_type === 'PRIMARY'
                              ? 'bg-amber-50 text-amber-700 border border-amber-200'
                              : 'bg-indigo-50 text-indigo-700 border border-indigo-200'
                          }`}>
                            {a.assignment_type}
                          </span>
                          <span className="text-slate-400 text-[10px]">Valid from: {a.valid_from}</span>
                        </div>
                      </div>
                      {canWrite && (
                        <button onClick={() => handleDeleteAssignment(a.assignment_id)} className="text-slate-400 hover:text-red-600 p-1">
                          <X className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Add / Edit Employee Modal */}
      {(isAddModalOpen || isEditModalOpen) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-2xl border border-slate-200 animate-in fade-in zoom-in-95">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <h3 className="font-bold text-base text-[#111827]">
                {editingEmployee ? 'Edit Employee Record' : 'Add New Employee'}
              </h3>
              <button
                onClick={() => { setIsAddModalOpen(false); setIsEditModalOpen(false); }}
                className="text-slate-400 hover:text-slate-600 p-1 rounded-lg"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {formError && (
              <div className="mt-4 p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-center space-x-2">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{formError}</span>
              </div>
            )}

            <form onSubmit={handleSaveEmployee} className="mt-4 space-y-4 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">First Name *</label>
                  <input
                    type="text"
                    required
                    value={formData.first_name}
                    onChange={(e) => setFormData({ ...formData, first_name: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Last Name</label>
                  <input
                    type="text"
                    value={formData.last_name}
                    onChange={(e) => setFormData({ ...formData, last_name: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Employee Code *</label>
                  <input
                    type="text"
                    required
                    value={formData.employee_code}
                    onChange={(e) => setFormData({ ...formData, employee_code: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Email *</label>
                  <input
                    type="email"
                    required
                    value={formData.email}
                    onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Operational Pod</label>
                  <select
                    value={formData.pod_id}
                    onChange={(e) => setFormData({ ...formData, pod_id: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500"
                  >
                    <option value="">Unassigned</option>
                    {pods.map(p => (
                      <option key={p.pod_id} value={p.pod_id}>{p.pod_name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Employment Status</label>
                  <select
                    value={formData.employment_status}
                    onChange={(e) => setFormData({ ...formData, employment_status: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500"
                  >
                    <option value="ACTIVE">Active</option>
                    <option value="INACTIVE">Inactive</option>
                    <option value="ON_NOTICE">On Notice</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Daily Capacity (Hours)</label>
                  <input
                    type="number"
                    step="0.5"
                    min="1"
                    max="24"
                    value={formData.daily_capacity_hours}
                    onChange={(e) => setFormData({ ...formData, daily_capacity_hours: parseFloat(e.target.value) })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Weekly Capacity (Hours)</label>
                  <input
                    type="number"
                    step="1"
                    min="1"
                    max="168"
                    value={formData.weekly_capacity_hours}
                    onChange={(e) => setFormData({ ...formData, weekly_capacity_hours: parseFloat(e.target.value) })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 focus:outline-none focus:border-teal-500"
                  />
                </div>
              </div>

              <div className="pt-4 border-t border-slate-100 flex justify-end space-x-2">
                <button
                  type="button"
                  onClick={() => { setIsAddModalOpen(false); setIsEditModalOpen(false); }}
                  className="px-4 py-2 rounded-xl text-slate-600 hover:bg-slate-100 transition font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={actionLoading}
                  className="px-4 py-2 rounded-xl bg-[#0D9488] hover:bg-teal-700 text-white font-semibold shadow-sm transition disabled:opacity-50"
                >
                  {actionLoading ? 'Saving...' : editingEmployee ? 'Update Employee' : 'Create Employee'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

