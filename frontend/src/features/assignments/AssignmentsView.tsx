import React, { useState, useEffect } from 'react';
import {
  Briefcase,
  Search,
  Filter,
  Plus,
  Edit2,
  Trash2,
  CheckCircle2,
  XCircle,
  X,
  AlertCircle,
  Calendar,
  Layers,
  Building2,
  Activity
} from 'lucide-react';
import {
  fetchAssignments,
  createAssignment,
  updateAssignment,
  deleteAssignment,
  fetchEmployees,
  fetchBrands,
  fetchProcesses,
  Assignment,
  Employee,
  Brand,
  Process
} from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const AssignmentsView: React.FC = () => {
  const { canWrite } = useAuth();
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [total, setTotal] = useState(0);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [brands, setBrands] = useState<Brand[]>([]);
  const [processes, setProcesses] = useState<Process[]>([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [employeeFilter, setEmployeeFilter] = useState('');
  const [brandFilter, setBrandFilter] = useState('');
  const [processFilter, setProcessFilter] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [skip, setSkip] = useState(0);
  const limit = 20;

  // Modal State
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingAssignment, setEditingAssignment] = useState<Assignment | null>(null);
  const [formData, setFormData] = useState({
    employee_id: '',
    brand_id: '',
    process_id: '',
    assignment_type: 'PRIMARY',
    priority: 1,
    valid_from: '2026-12-01',
    valid_to: '',
    is_active: true,
    notes: '',
  });

  const [formError, setFormError] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const [asgRes, empList, brandList, procList] = await Promise.all([
        fetchAssignments({
          employee_id: employeeFilter || undefined,
          brand_id: brandFilter || undefined,
          process_id: processFilter || undefined,
          assignment_type: typeFilter || undefined,
          skip,
          limit,
        }),
        fetchEmployees({ limit: 100 }),
        fetchBrands({ limit: 100 }),
        fetchProcesses(),
      ]);
      setAssignments(asgRes.items);
      setTotal(asgRes.total);
      setEmployees(empList.items);
      setBrands(brandList.items);
      setProcesses(procList);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [employeeFilter, brandFilter, processFilter, typeFilter, skip]);

  const handleOpenAdd = () => {
    setEditingAssignment(null);
    setFormData({
      employee_id: employees[0]?.employee_id || '',
      brand_id: brands[0]?.brand_id || '',
      process_id: processes[0]?.process_id || '',
      assignment_type: 'PRIMARY',
      priority: 1,
      valid_from: '2026-12-01',
      valid_to: '',
      is_active: true,
      notes: '',
    });
    setFormError(null);
    setIsModalOpen(true);
  };

  const handleOpenEdit = (asg: Assignment) => {
    setEditingAssignment(asg);
    setFormData({
      employee_id: asg.employee_id,
      brand_id: asg.brand_id,
      process_id: asg.process_id,
      assignment_type: asg.assignment_type,
      priority: asg.priority,
      valid_from: asg.valid_from,
      valid_to: asg.valid_to || '',
      is_active: asg.is_active,
      notes: asg.notes || '',
    });
    setFormError(null);
    setIsModalOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionLoading(true);
    setFormError(null);
    try {
      if (editingAssignment) {
        await updateAssignment(editingAssignment.assignment_id, {
          assignment_type: formData.assignment_type,
          priority: formData.priority,
          valid_from: formData.valid_from,
          valid_to: formData.valid_to || undefined,
          is_active: formData.is_active,
          notes: formData.notes,
        });
      } else {
        await createAssignment({
          ...formData,
          valid_to: formData.valid_to || undefined,
        });
      }
      setIsModalOpen(false);
      loadData();
    } catch (err: any) {
      setFormError(err.response?.data?.detail || err.message || 'Operation failed');
    } finally {
      setActionLoading(false);
    }
  };

  const handleDelete = async (asgId: string) => {
    if (!confirm('Are you sure you want to delete this resource assignment?')) return;
    try {
      await deleteAssignment(asgId);
      loadData();
    } catch (err) {
      console.error(err);
    }
  };

  return (
    <div className="space-y-6">
      {/* Top Filter Bar */}
      <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm flex flex-col sm:flex-row justify-between items-stretch sm:items-center gap-4">
        <div className="flex flex-1 flex-wrap items-center gap-3">
          {/* Employee Filter */}
          <select
            value={employeeFilter}
            onChange={(e) => { setEmployeeFilter(e.target.value); setSkip(0); }}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-slate-700 focus:outline-none focus:border-teal-500"
          >
            <option value="">All Employees</option>
            {employees.map(e => (
              <option key={e.employee_id} value={e.employee_id}>
                {e.first_name} {e.last_name || ''} ({e.employee_code})
              </option>
            ))}
          </select>

          {/* Brand Filter */}
          <select
            value={brandFilter}
            onChange={(e) => { setBrandFilter(e.target.value); setSkip(0); }}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-slate-700 focus:outline-none focus:border-teal-500"
          >
            <option value="">All Brands</option>
            {brands.map(b => (
              <option key={b.brand_id} value={b.brand_id}>{b.brand_name}</option>
            ))}
          </select>

          {/* Process Filter */}
          <select
            value={processFilter}
            onChange={(e) => { setProcessFilter(e.target.value); setSkip(0); }}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-slate-700 focus:outline-none focus:border-teal-500"
          >
            <option value="">All Processes</option>
            {processes.map(p => (
              <option key={p.process_id} value={p.process_id}>{p.process_name} ({p.process_code})</option>
            ))}
          </select>

          {/* Type Filter */}
          <select
            value={typeFilter}
            onChange={(e) => { setTypeFilter(e.target.value); setSkip(0); }}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-slate-700 focus:outline-none focus:border-teal-500"
          >
            <option value="">All Assignment Types</option>
            <option value="PRIMARY">PRIMARY</option>
            <option value="BACKUP">BACKUP</option>
            <option value="TEMPORARY">TEMPORARY</option>
          </select>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenAdd}
            className="inline-flex items-center space-x-2 px-4 py-2 rounded-xl bg-[#0D9488] hover:bg-teal-700 text-white text-xs font-semibold shadow-sm transition"
          >
            <Plus className="w-4 h-4" />
            <span>New Assignment</span>
          </button>
        )}
      </div>

      {/* Assignments Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50/80 text-slate-500 font-semibold uppercase tracking-wider border-b border-slate-200">
              <tr>
                <th className="py-3 px-4">Assignment ID</th>
                <th className="py-3 px-4">Employee</th>
                <th className="py-3 px-4">Brand</th>
                <th className="py-3 px-4">Process</th>
                <th className="py-3 px-4">Type</th>
                <th className="py-3 px-4">Priority</th>
                <th className="py-3 px-4">Validity</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr><td colSpan={8} className="text-center py-10 text-slate-400">Loading assignments...</td></tr>
              ) : assignments.length === 0 ? (
                <tr><td colSpan={8} className="text-center py-10 text-slate-400">No assignments found matching criteria.</td></tr>
              ) : (
                assignments.map((asg) => (
                  <tr key={asg.assignment_id} className="hover:bg-slate-50/60 transition">
                    <td className="py-3 px-4 font-mono font-bold text-teal-700">{asg.assignment_id}</td>
                    <td className="py-3 px-4 font-semibold text-[#111827]">{asg.employee_name}</td>
                    <td className="py-3 px-4 font-medium text-slate-800">{asg.brand_name}</td>
                    <td className="py-3 px-4">
                      <span className="font-mono text-xs font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-700 border border-slate-200">
                        {asg.process_code}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                        asg.assignment_type === 'PRIMARY'
                          ? 'bg-amber-50 text-amber-700 border border-amber-200'
                          : 'bg-indigo-50 text-indigo-700 border border-indigo-200'
                      }`}>
                        {asg.assignment_type}
                      </span>
                    </td>
                    <td className="py-3 px-4 font-mono font-bold text-slate-700">{asg.priority}</td>
                    <td className="py-3 px-4 text-slate-500 text-[11px]">
                      {asg.valid_from} &rarr; {asg.valid_to || 'Indefinite'}
                    </td>
                    <td className="py-3 px-4 text-right">
                      {canWrite ? (
                        <div className="flex items-center justify-end space-x-1.5">
                          <button
                            onClick={() => handleOpenEdit(asg)}
                            className="p-1.5 rounded-lg text-slate-500 hover:text-blue-700 hover:bg-blue-50 transition"
                            title="Edit"
                          >
                            <Edit2 className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(asg.assignment_id)}
                            className="p-1.5 rounded-lg text-slate-400 hover:text-red-700 hover:bg-red-50 transition"
                            title="Delete"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ) : (
                        <span className="text-slate-400 text-[11px] italic">Read-only</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="p-4 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500 bg-slate-50/50">
          <span>Showing <strong>{assignments.length}</strong> of <strong>{total}</strong> assignments</span>
          <div className="flex space-x-2">
            <button
              onClick={() => setSkip(Math.max(0, skip - limit))}
              disabled={skip === 0}
              className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              onClick={() => setSkip(skip + limit)}
              disabled={skip + limit >= total}
              className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {/* Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <h3 className="font-bold text-base text-[#111827]">
                {editingAssignment ? 'Edit Assignment' : 'Create Brand/Process Assignment'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>

            {formError && (
              <div className="mt-3 p-3 rounded-xl bg-red-50 text-red-700 text-xs flex items-center space-x-2">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{formError}</span>
              </div>
            )}

            <form onSubmit={handleSave} className="mt-4 space-y-3 text-xs">
              {!editingAssignment && (
                <>
                  <div>
                    <label className="block text-slate-600 font-medium mb-1">Employee *</label>
                    <select
                      value={formData.employee_id}
                      onChange={(e) => setFormData({ ...formData, employee_id: e.target.value })}
                      className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                    >
                      {employees.map(e => (
                        <option key={e.employee_id} value={e.employee_id}>
                          {e.first_name} {e.last_name || ''} ({e.employee_code})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-slate-600 font-medium mb-1">Brand *</label>
                      <select
                        value={formData.brand_id}
                        onChange={(e) => setFormData({ ...formData, brand_id: e.target.value })}
                        className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                      >
                        {brands.map(b => (
                          <option key={b.brand_id} value={b.brand_id}>{b.brand_name}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-slate-600 font-medium mb-1">Process *</label>
                      <select
                        value={formData.process_id}
                        onChange={(e) => setFormData({ ...formData, process_id: e.target.value })}
                        className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                      >
                        {processes.map(p => (
                          <option key={p.process_id} value={p.process_id}>{p.process_name}</option>
                        ))}
                      </select>
                    </div>
                  </div>
                </>
              )}

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Assignment Type</label>
                  <select
                    value={formData.assignment_type}
                    onChange={(e) => setFormData({ ...formData, assignment_type: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                  >
                    <option value="PRIMARY">PRIMARY</option>
                    <option value="BACKUP">BACKUP</option>
                    <option value="TEMPORARY">TEMPORARY</option>
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Priority (1 = Highest)</label>
                  <input
                    type="number"
                    min="1"
                    max="10"
                    value={formData.priority}
                    onChange={(e) => setFormData({ ...formData, priority: parseInt(e.target.value) || 1 })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Valid From *</label>
                  <input
                    type="date"
                    required
                    value={formData.valid_from}
                    onChange={(e) => setFormData({ ...formData, valid_from: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Valid To (Optional)</label>
                  <input
                    type="date"
                    value={formData.valid_to}
                    onChange={(e) => setFormData({ ...formData, valid_to: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                  />
                </div>
              </div>

              <div className="pt-3 border-t border-slate-100 flex justify-end space-x-2">
                <button
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  className="px-4 py-2 rounded-xl text-slate-600 hover:bg-slate-100"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={actionLoading}
                  className="px-4 py-2 rounded-xl bg-[#0D9488] text-white font-semibold"
                >
                  {actionLoading ? 'Saving...' : editingAssignment ? 'Update' : 'Create'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

