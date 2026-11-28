import React, { useState, useEffect } from 'react';
import {
  Gauge, Search, Plus, Filter, Edit, Trash2, X, AlertTriangle, CheckCircle2, Clock, ShieldCheck
} from 'lucide-react';
import {
  getCapacities, auditMissingCapacities, createCapacity, updateCapacity, deleteCapacity,
  EmployeeCapacity, CapacityAudit
} from '../../api/scheduling';
import { getEmployees, Employee } from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const EmployeeCapacityView: React.FC = () => {
  const { canWrite } = useAuth();
  const [capacities, setCapacities] = useState<EmployeeCapacity[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [audit, setAudit] = useState<CapacityAudit | null>(null);
  const [loading, setLoading] = useState(true);

  // Filters
  const [search, setSearch] = useState('');

  // Modals
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingCap, setEditingCap] = useState<EmployeeCapacity | null>(null);
  const [formData, setFormData] = useState({
    employee_id: '',
    max_hours_per_day: 8.0,
    max_hours_per_week: 48.0,
    min_rest_hours_between_shifts: 11.0,
    effective_from: '2026-01-01',
    effective_to: ''
  });
  const [submitting, setSubmitting] = useState(false);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [capData, auditData, empsData] = await Promise.all([
        getCapacities(),
        auditMissingCapacities(),
        getEmployees()
      ]);
      setCapacities(capData);
      setAudit(auditData);
      setEmployees(empsData);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handleOpenCreate = () => {
    setEditingCap(null);
    setFormData({
      employee_id: employees[0]?.employee_id || '',
      max_hours_per_day: 8.0,
      max_hours_per_week: 48.0,
      min_rest_hours_between_shifts: 11.0,
      effective_from: new Date().toISOString().split('T')[0],
      effective_to: ''
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (c: EmployeeCapacity) => {
    setEditingCap(c);
    setFormData({
      employee_id: c.employee_id,
      max_hours_per_day: Number(c.max_hours_per_day),
      max_hours_per_week: Number(c.max_hours_per_week),
      min_rest_hours_between_shifts: Number(c.min_rest_hours_between_shifts),
      effective_from: c.effective_from,
      effective_to: c.effective_to || ''
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const payload: any = {
        ...formData,
        effective_to: formData.effective_to || null
      };

      if (editingCap) {
        await updateCapacity(editingCap.capacity_id, payload);
      } else {
        await createCapacity(payload);
      }
      setIsModalOpen(false);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save employee capacity.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Delete capacity record ${id}?`)) return;
    try {
      await deleteCapacity(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete capacity record.');
    }
  };

  const filtered = capacities.filter(c => {
    const qMatch = !search ||
      c.employee_id.toLowerCase().includes(search.toLowerCase()) ||
      (c.employee_name || '').toLowerCase().includes(search.toLowerCase()) ||
      c.capacity_id.toLowerCase().includes(search.toLowerCase());
    return qMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Gauge className="w-5 h-5 text-teal-600" />
            Employee Capacity Management
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Daily/weekly hour thresholds and statutory rest hour safeguards ({capacities.length} configured)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Capacity Record
          </button>
        )}
      </div>

      {/* Audit Banner */}
      {audit && (
        <div className={`p-4 rounded-2xl border flex items-center justify-between text-xs shadow-xs ${
          audit.missing_count === 0
            ? 'bg-emerald-50/60 border-emerald-200 text-emerald-800'
            : 'bg-amber-50 border-amber-300 text-amber-800'
        }`}>
          <div className="flex items-center gap-3">
            {audit.missing_count === 0 ? (
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
            ) : (
              <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0" />
            )}
            <div>
              <span className="font-bold block">
                {audit.missing_count === 0 ? '100% Capacity Configuration Verified' : `${audit.missing_count} Employees Missing Capacity`}
              </span>
              <span className="text-[11px] opacity-90">
                Configured: {audit.configured_count} of {audit.total_active_employees} active employees.
              </span>
            </div>
          </div>
          <span className="font-mono font-bold px-2.5 py-1 rounded-lg bg-white/80 border border-slate-200">
            {audit.configured_count}/{audit.total_active_employees} Configured
          </span>
        </div>
      )}

      {/* Filter Toolbar */}
      <div className="flex items-center justify-between gap-3 bg-white p-4 rounded-xl border border-slate-200/80 text-xs shadow-xs">
        <div className="relative min-w-[240px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search employee name or ID..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 placeholder-slate-400 focus:outline-none focus:border-teal-500"
          />
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading capacity records...</div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center text-xs text-slate-400">No capacity records found.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Capacity ID</th>
                  <th className="py-3 px-4">Employee</th>
                  <th className="py-3 px-4 text-center">Max Daily Hours</th>
                  <th className="py-3 px-4 text-center">Max Weekly Hours</th>
                  <th className="py-3 px-4 text-center">Min Rest Between Shifts</th>
                  <th className="py-3 px-4">Effective Span</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filtered.map(c => (
                  <tr key={c.capacity_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{c.capacity_id}</td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-900 block">{c.employee_name || c.employee_id}</span>
                      <span className="text-[10px] text-slate-400 font-mono block">{c.employee_id}</span>
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <span className="px-2.5 py-1 rounded-lg bg-teal-50 border border-teal-200 text-teal-800 font-mono font-bold">
                        {Number(c.max_hours_per_day).toFixed(1)} hrs
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <span className="px-2.5 py-1 rounded-lg bg-blue-50 border border-blue-200 text-blue-800 font-mono font-bold">
                        {Number(c.max_hours_per_week).toFixed(1)} hrs
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <span className="px-2.5 py-1 rounded-lg bg-slate-100 font-mono font-semibold text-slate-700">
                        {Number(c.min_rest_hours_between_shifts).toFixed(1)} hrs
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-slate-500 font-mono text-[11px]">
                      {c.effective_from} → {c.effective_to || 'Indefinite'}
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => handleOpenEdit(c)}
                            className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                            title="Edit"
                          >
                            <Edit className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(c.capacity_id)}
                            className="p-1 text-slate-400 hover:text-rose-600 rounded hover:bg-slate-100 transition"
                            title="Delete"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                {editingCap ? `Edit Capacity (${editingCap.capacity_id})` : 'New Capacity Record'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Employee</label>
                <select
                  disabled={!!editingCap}
                  value={formData.employee_id}
                  onChange={(e) => setFormData({ ...formData, employee_id: e.target.value })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 disabled:opacity-60"
                >
                  {employees.map(e => (
                    <option key={e.employee_id} value={e.employee_id}>{e.employee_code} – {e.full_name}</option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Max Hours / Day</label>
                  <input
                    type="number"
                    step="0.5"
                    min="1"
                    max="24"
                    required
                    value={formData.max_hours_per_day}
                    onChange={(e) => setFormData({ ...formData, max_hours_per_day: parseFloat(e.target.value) || 8 })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Max Hours / Week</label>
                  <input
                    type="number"
                    step="1"
                    min="1"
                    max="168"
                    required
                    value={formData.max_hours_per_week}
                    onChange={(e) => setFormData({ ...formData, max_hours_per_week: parseFloat(e.target.value) || 48 })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Min Rest Between Shifts (Hours)</label>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  max="24"
                  required
                  value={formData.min_rest_hours_between_shifts}
                  onChange={(e) => setFormData({ ...formData, min_rest_hours_between_shifts: parseFloat(e.target.value) || 11 })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Effective From</label>
                  <input
                    type="date"
                    required
                    value={formData.effective_from}
                    onChange={(e) => setFormData({ ...formData, effective_from: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Effective To (Optional)</label>
                  <input
                    type="date"
                    value={formData.effective_to}
                    onChange={(e) => setFormData({ ...formData, effective_to: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                  />
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  className="px-4 py-2 border border-slate-200 rounded-xl text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="px-4 py-2 bg-teal-600 hover:bg-teal-700 text-white rounded-xl font-bold shadow-xs transition"
                >
                  {submitting ? 'Saving...' : editingCap ? 'Update Capacity' : 'Create Capacity'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

