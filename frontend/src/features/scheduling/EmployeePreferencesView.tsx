import React, { useState, useEffect } from 'react';
import {
  Heart, Search, Plus, Filter, Edit, Trash2, X, Sliders, AlertCircle
} from 'lucide-react';
import {
  getPreferences, createPreference, updatePreference, deletePreference,
  EmployeePreference, getShifts, Shift
} from '../../api/scheduling';
import { getEmployees, Employee } from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const EmployeePreferencesView: React.FC = () => {
  const { canWrite } = useAuth();
  const [preferences, setPreferences] = useState<EmployeePreference[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('');

  // Modal
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingPref, setEditingPref] = useState<EmployeePreference | null>(null);
  const [formData, setFormData] = useState({
    employee_id: '',
    preference_type: 'PREFERRED_OFF' as 'PREFERRED_OFF' | 'PREFERRED_WORK' | 'PREFERRED_SHIFT',
    weekday: null as number | null,
    specific_date: '',
    preferred_shift_id: '',
    weight: 10,
    is_active: true
  });
  const [submitting, setSubmitting] = useState(false);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [prefsData, empsData, shiftsData] = await Promise.all([
        getPreferences(),
        getEmployees(),
        getShifts()
      ]);
      setPreferences(prefsData);
      setEmployees(empsData);
      setShifts(shiftsData);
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
    setEditingPref(null);
    setFormData({
      employee_id: employees[0]?.employee_id || '',
      preference_type: 'PREFERRED_OFF',
      weekday: 0,
      specific_date: '',
      preferred_shift_id: '',
      weight: 10,
      is_active: true
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (p: EmployeePreference) => {
    setEditingPref(p);
    setFormData({
      employee_id: p.employee_id,
      preference_type: p.preference_type,
      weekday: p.weekday !== undefined && p.weekday !== null ? p.weekday : null,
      specific_date: p.specific_date || '',
      preferred_shift_id: p.preferred_shift_id || '',
      weight: p.weight,
      is_active: p.is_active
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const payload: any = {
        employee_id: formData.employee_id,
        preference_type: formData.preference_type,
        weekday: formData.weekday !== null && formData.weekday !== -1 ? formData.weekday : null,
        specific_date: formData.specific_date || null,
        preferred_shift_id: formData.preferred_shift_id || null,
        weight: formData.weight,
        is_active: formData.is_active
      };

      if (editingPref) {
        await updatePreference(editingPref.preference_id, payload);
      } else {
        await createPreference(payload);
      }
      setIsModalOpen(false);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save preference.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Delete preference ${id}?`)) return;
    try {
      await deletePreference(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete preference.');
    }
  };

  const weekdayLabels = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

  const filtered = preferences.filter(p => {
    const tMatch = !typeFilter || p.preference_type === typeFilter;
    const sMatch = !search ||
      p.employee_id.toLowerCase().includes(search.toLowerCase()) ||
      (p.employee_name || '').toLowerCase().includes(search.toLowerCase()) ||
      p.preference_id.toLowerCase().includes(search.toLowerCase());
    return tMatch && sMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Heart className="w-5 h-5 text-rose-500" />
            Employee Preferences
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Soft constraints for roster optimization (weight scale 1–100, {preferences.length} configured)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Preference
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

        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 font-semibold focus:outline-none focus:border-teal-500"
        >
          <option value="">All Preference Types</option>
          <option value="PREFERRED_OFF">Preferred Off</option>
          <option value="PREFERRED_WORK">Preferred Work</option>
          <option value="PREFERRED_SHIFT">Preferred Shift</option>
        </select>
      </div>

      {/* Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading preferences...</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Pref ID</th>
                  <th className="py-3 px-4">Employee</th>
                  <th className="py-3 px-4">Type</th>
                  <th className="py-3 px-4">Preference Target</th>
                  <th className="py-3 px-4">Optimization Weight (1-100)</th>
                  <th className="py-3 px-4">Status</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filtered.map(p => (
                  <tr key={p.preference_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{p.preference_id}</td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-900 block">{p.employee_name || p.employee_id}</span>
                      <span className="text-[10px] text-slate-400 font-mono block">{p.employee_id}</span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                        p.preference_type === 'PREFERRED_OFF'
                          ? 'bg-amber-50 text-amber-700 border border-amber-200'
                          : p.preference_type === 'PREFERRED_WORK'
                          ? 'bg-blue-50 text-blue-700 border border-blue-200'
                          : 'bg-purple-50 text-purple-700 border border-purple-200'
                      }`}>
                        {p.preference_type.replace('_', ' ')}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      {p.weekday !== null && p.weekday !== undefined && (
                        <span className="px-2 py-0.5 rounded bg-slate-100 font-bold text-slate-800">
                          {weekdayLabels[p.weekday]}
                        </span>
                      )}
                      {p.specific_date && (
                        <span className="px-2 py-0.5 rounded bg-slate-100 font-mono text-slate-800 ml-1">
                          {p.specific_date}
                        </span>
                      )}
                      {p.shift_name && (
                        <span className="px-2 py-0.5 rounded bg-purple-100 text-purple-800 font-bold ml-1">
                          {p.shift_name}
                        </span>
                      )}
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="flex items-center gap-2 max-w-[140px]">
                        <div className="flex-1 bg-slate-100 rounded-full h-2 overflow-hidden">
                          <div
                            className="bg-teal-500 h-2 rounded-full"
                            style={{ width: `${p.weight}%` }}
                          />
                        </div>
                        <span className="font-mono font-bold text-slate-900 text-[11px] w-6 text-right">
                          {p.weight}
                        </span>
                      </div>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                        p.is_active ? 'bg-teal-50 text-teal-700' : 'bg-slate-100 text-slate-500'
                      }`}>
                        {p.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => handleOpenEdit(p)}
                            className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                            title="Edit"
                          >
                            <Edit className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(p.preference_id)}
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
                {editingPref ? `Edit Preference (${editingPref.preference_id})` : 'New Employee Preference'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Employee</label>
                <select
                  disabled={!!editingPref}
                  value={formData.employee_id}
                  onChange={(e) => setFormData({ ...formData, employee_id: e.target.value })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 disabled:opacity-60"
                >
                  {employees.map(e => (
                    <option key={e.employee_id} value={e.employee_id}>{e.employee_code} – {e.full_name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Preference Type</label>
                <select
                  value={formData.preference_type}
                  onChange={(e) => setFormData({ ...formData, preference_type: e.target.value as any })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                >
                  <option value="PREFERRED_OFF">PREFERRED_OFF (Prefers day off)</option>
                  <option value="PREFERRED_WORK">PREFERRED_WORK (Prefers working)</option>
                  <option value="PREFERRED_SHIFT">PREFERRED_SHIFT (Prefers shift timing)</option>
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Weekday (Optional)</label>
                  <select
                    value={formData.weekday !== null ? formData.weekday : -1}
                    onChange={(e) => setFormData({ ...formData, weekday: parseInt(e.target.value) >= 0 ? parseInt(e.target.value) : null })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                  >
                    <option value="-1">-- None --</option>
                    {weekdayLabels.map((lbl, idx) => (
                      <option key={lbl} value={idx}>{lbl}</option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Preferred Shift (Optional)</label>
                  <select
                    value={formData.preferred_shift_id}
                    onChange={(e) => setFormData({ ...formData, preferred_shift_id: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                  >
                    <option value="">-- None --</option>
                    {shifts.map(s => (
                      <option key={s.shift_id} value={s.shift_id}>{s.shift_name}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-slate-600 font-semibold">Preference Weight (1 - 100)</label>
                  <span className="font-mono font-bold text-teal-700 bg-teal-50 px-2 py-0.5 rounded">
                    {formData.weight}
                  </span>
                </div>
                <input
                  type="range"
                  min="1"
                  max="100"
                  value={formData.weight}
                  onChange={(e) => setFormData({ ...formData, weight: parseInt(e.target.value) || 5 })}
                  className="w-full accent-teal-600"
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
                  {submitting ? 'Saving...' : editingPref ? 'Update Preference' : 'Create Preference'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

