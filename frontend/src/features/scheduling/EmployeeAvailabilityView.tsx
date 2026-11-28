import React, { useState, useEffect } from 'react';
import {
  CalendarCheck, Search, Plus, Filter, Edit, Trash2, X, AlertCircle, Calendar
} from 'lucide-react';
import {
  getAvailabilities, createAvailability, updateAvailability, deleteAvailability,
  EmployeeAvailability
} from '../../api/scheduling';
import { getEmployees, Employee } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { usePlanningPeriod } from '../../context/PlanningPeriodContext';

export const EmployeeAvailabilityView: React.FC = () => {
  const { canWrite } = useAuth();
  const { formattedPeriod, periodStartDate, periodEndDate } = usePlanningPeriod();
  const [availabilities, setAvailabilities] = useState<EmployeeAvailability[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [filterTargetMonth, setFilterTargetMonth] = useState(false);

  // Modals
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingAv, setEditingAv] = useState<EmployeeAvailability | null>(null);
  const [formData, setFormData] = useState({
    employee_id: '',
    availability_date: '',
    availability_status: 'UNAVAILABLE' as 'AVAILABLE' | 'UNAVAILABLE',
    reason: '',
    source: 'MANAGER' as 'EMPLOYEE' | 'MANAGER' | 'SYSTEM'
  });
  const [submitting, setSubmitting] = useState(false);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [avData, empsData] = await Promise.all([
        getAvailabilities(),
        getEmployees()
      ]);
      setAvailabilities(avData);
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
    setEditingAv(null);
    setFormData({
      employee_id: employees[0]?.employee_id || '',
      availability_date: periodStartDate,
      availability_status: 'UNAVAILABLE',
      reason: '',
      source: 'MANAGER'
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (av: EmployeeAvailability) => {
    setEditingAv(av);
    setFormData({
      employee_id: av.employee_id,
      availability_date: av.availability_date,
      availability_status: av.availability_status,
      reason: av.reason || '',
      source: av.source
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (editingAv) {
        await updateAvailability(editingAv.availability_id, formData);
      } else {
        await createAvailability(formData);
      }
      setIsModalOpen(false);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save availability record.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Delete availability record ${id}?`)) return;
    try {
      await deleteAvailability(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete availability record.');
    }
  };

  const filtered = availabilities.filter(av => {
    const sMatch = !statusFilter || av.availability_status === statusFilter;
    const qMatch = !search ||
      av.employee_id.toLowerCase().includes(search.toLowerCase()) ||
      (av.employee_name || '').toLowerCase().includes(search.toLowerCase()) ||
      av.availability_id.toLowerCase().includes(search.toLowerCase());
    const mMatch = !filterTargetMonth || (av.availability_date >= periodStartDate && av.availability_date <= periodEndDate);
    return sMatch && qMatch && mMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <CalendarCheck className="w-5 h-5 text-teal-600" />
            Employee Availability
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Explicit employee availability and unavailability records for specific dates ({availabilities.length} configured)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Availability
          </button>
        )}
      </div>

      {/* Filter Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-4 rounded-xl border border-slate-200/80 text-xs shadow-xs">
        <div className="relative min-w-[220px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search employee name or ID..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 placeholder-slate-400 focus:outline-none focus:border-teal-500"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Target Month Filter Toggle */}
          <button
            type="button"
            onClick={() => setFilterTargetMonth(prev => !prev)}
            className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold border transition cursor-pointer ${
              filterTargetMonth
                ? 'bg-teal-50 border-teal-300 text-teal-800 shadow-2xs'
                : 'bg-slate-50 hover:bg-slate-100 border-slate-200 text-slate-600'
            }`}
            title={`Toggle filtering availability records in ${formattedPeriod}`}
          >
            <Calendar className={`w-3.5 h-3.5 ${filterTargetMonth ? 'text-teal-600' : 'text-slate-400'}`} />
            <span>{formattedPeriod} Only</span>
          </button>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 font-semibold focus:outline-none focus:border-teal-500"
          >
            <option value="">All Statuses</option>
            <option value="AVAILABLE">AVAILABLE</option>
            <option value="UNAVAILABLE">UNAVAILABLE</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading availability records...</div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center text-xs text-slate-400">No availability records matching filters.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Record ID</th>
                  <th className="py-3 px-4">Employee</th>
                  <th className="py-3 px-4">Date</th>
                  <th className="py-3 px-4">Availability Status</th>
                  <th className="py-3 px-4">Reason / Activity</th>
                  <th className="py-3 px-4">Source</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filtered.map(av => (
                  <tr key={av.availability_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{av.availability_id}</td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-900 block">{av.employee_name || av.employee_id}</span>
                      <span className="text-[10px] text-slate-400 font-mono block">{av.employee_id}</span>
                    </td>
                    <td className="py-3.5 px-4 font-mono text-slate-800 text-[11px]">{av.availability_date}</td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                        av.availability_status === 'AVAILABLE'
                          ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                          : 'bg-rose-50 text-rose-700 border border-rose-200'
                      }`}>
                        {av.availability_status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-slate-600 max-w-xs truncate" title={av.reason || ''}>
                      {av.reason || '—'}
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px] font-mono">
                        {av.source}
                      </span>
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => handleOpenEdit(av)}
                            className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                            title="Edit"
                          >
                            <Edit className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(av.availability_id)}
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
                {editingAv ? `Edit Availability (${editingAv.availability_id})` : 'New Availability Record'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Employee</label>
                <select
                  disabled={!!editingAv}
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
                  <label className="block text-slate-600 font-semibold mb-1">Date</label>
                  <input
                    type="date"
                    required
                    disabled={!!editingAv}
                    value={formData.availability_date}
                    onChange={(e) => setFormData({ ...formData, availability_date: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono disabled:opacity-60"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Availability</label>
                  <select
                    value={formData.availability_status}
                    onChange={(e) => setFormData({ ...formData, availability_status: e.target.value as any })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                  >
                    <option value="UNAVAILABLE">UNAVAILABLE</option>
                    <option value="AVAILABLE">AVAILABLE</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Reason / Context</label>
                <input
                  type="text"
                  placeholder="e.g. Training day, client on-site, internal activity"
                  value={formData.reason}
                  onChange={(e) => setFormData({ ...formData, reason: e.target.value })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                />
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
                  {submitting ? 'Saving...' : editingAv ? 'Update Record' : 'Create Record'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

