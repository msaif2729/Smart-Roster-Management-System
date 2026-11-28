import React, { useState, useEffect } from 'react';
import {
  Calendar, Search, Filter, Edit, CheckCircle2, User, Clock, X
} from 'lucide-react';
import {
  getWeeklyOffPolicies, updateWeeklyOffPolicy, WeeklyOffPolicy
} from '../../api/scheduling';
import { useAuth } from '../../context/AuthContext';

export const WeeklyOffPoliciesView: React.FC = () => {
  const { canWrite } = useAuth();
  const [policies, setPolicies] = useState<WeeklyOffPolicy[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('');

  // Edit Modal
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingPolicy, setEditingPolicy] = useState<WeeklyOffPolicy | null>(null);
  const [formData, setFormData] = useState({
    offs_per_week: 1,
    policy_type: 'FLEXIBLE' as 'FIXED' | 'FLEXIBLE',
    fixed_weekdays: [] as number[],
    is_active: true
  });
  const [submitting, setSubmitting] = useState(false);

  const fetchPolicies = async () => {
    setLoading(true);
    try {
      const data = await getWeeklyOffPolicies();
      setPolicies(data);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPolicies();
  }, []);

  const handleOpenEdit = (p: WeeklyOffPolicy) => {
    setEditingPolicy(p);
    setFormData({
      offs_per_week: p.offs_per_week,
      policy_type: p.policy_type,
      fixed_weekdays: [...(p.fixed_weekdays || [])],
      is_active: p.is_active
    });
    setIsModalOpen(true);
  };

  const handleToggleWeekday = (day: number) => {
    if (formData.fixed_weekdays.includes(day)) {
      setFormData({
        ...formData,
        fixed_weekdays: formData.fixed_weekdays.filter(d => d !== day)
      });
    } else {
      setFormData({
        ...formData,
        fixed_weekdays: [...formData.fixed_weekdays, day].sort()
      });
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingPolicy) return;

    if (formData.policy_type === 'FIXED' && formData.fixed_weekdays.length === 0) {
      alert('Please select at least one fixed off day for a FIXED policy.');
      return;
    }

    setSubmitting(true);
    try {
      await updateWeeklyOffPolicy(editingPolicy.weekly_off_policy_id, {
        offs_per_week: formData.offs_per_week,
        policy_type: formData.policy_type,
        fixed_weekdays: formData.policy_type === 'FIXED' ? formData.fixed_weekdays : []
      });
      setIsModalOpen(false);
      fetchPolicies();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to update policy.');
    } finally {
      setSubmitting(false);
    }
  };

  const weekdayLabels = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  const filtered = policies.filter(p => {
    const tMatch = !typeFilter || p.policy_type === typeFilter;
    const sMatch = !search ||
      p.employee_id.toLowerCase().includes(search.toLowerCase()) ||
      (p.employee_name || '').toLowerCase().includes(search.toLowerCase()) ||
      p.weekly_off_policy_id.toLowerCase().includes(search.toLowerCase());
    return tMatch && sMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Calendar className="w-5 h-5 text-teal-600" />
            Weekly-Off Policies
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Configured weekly rest allocations for all 30 employees ({policies.length} total policies)
          </p>
        </div>
      </div>

      {/* Filter Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-4 rounded-xl border border-slate-200/80 text-xs shadow-xs">
        <div className="relative min-w-[220px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search by employee name or ID..."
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
          <option value="">All Policy Types</option>
          <option value="FLEXIBLE">FLEXIBLE (Rotational Offs)</option>
          <option value="FIXED">FIXED (Designated Days)</option>
        </select>
      </div>

      {/* Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading weekly-off policies...</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Policy ID</th>
                  <th className="py-3 px-4">Employee</th>
                  <th className="py-3 px-4">Offs / Week</th>
                  <th className="py-3 px-4">Policy Type</th>
                  <th className="py-3 px-4">Designated Fixed Days</th>
                  <th className="py-3 px-4">Effective Span</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filtered.map(p => (
                  <tr key={p.weekly_off_policy_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{p.weekly_off_policy_id}</td>
                    <td className="py-3.5 px-4">
                      <div className="flex items-center gap-2">
                        <div className="w-6 h-6 rounded-full bg-teal-50 text-teal-700 flex items-center justify-center font-bold text-[10px]">
                          {p.employee_id.slice(-2)}
                        </div>
                        <div>
                          <span className="font-semibold text-slate-900 block">{p.employee_name || p.employee_id}</span>
                          <span className="text-[10px] text-slate-400 font-mono block">{p.employee_id}</span>
                        </div>
                      </div>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-800 font-bold">
                        {p.offs_per_week} day{p.offs_per_week !== 1 ? 's' : ''}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                        p.policy_type === 'FLEXIBLE'
                          ? 'bg-blue-50 text-blue-700 border border-blue-200'
                          : 'bg-teal-50 text-teal-700 border border-teal-200'
                      }`}>
                        {p.policy_type}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      {p.policy_type === 'FIXED' && p.fixed_weekdays.length > 0 ? (
                        <div className="flex items-center gap-1">
                          {p.fixed_weekdays.map(d => (
                            <span key={d} className="px-2 py-0.5 rounded bg-teal-600 text-white font-bold text-[10px]">
                              {weekdayLabels[d]}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <span className="text-slate-400 italic text-[11px]">Dynamic Optimization</span>
                      )}
                    </td>
                    <td className="py-3.5 px-4 text-slate-500 font-mono text-[11px]">
                      {p.effective_from} → {p.effective_to || 'Indefinite'}
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <button
                          onClick={() => handleOpenEdit(p)}
                          className="p-1.5 text-slate-400 hover:text-teal-600 rounded-lg hover:bg-slate-100 transition"
                          title="Configure Policy"
                        >
                          <Edit className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Edit Modal */}
      {isModalOpen && editingPolicy && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                Configure Weekly-Off Policy ({editingPolicy.employee_name || editingPolicy.employee_id})
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Policy Type</label>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setFormData({ ...formData, policy_type: 'FLEXIBLE', fixed_weekdays: [] })}
                    className={`py-2 px-3 rounded-xl border font-bold text-center transition ${
                      formData.policy_type === 'FLEXIBLE'
                        ? 'bg-teal-50 border-teal-500 text-teal-800 shadow-2xs'
                        : 'bg-slate-50 border-slate-200 text-slate-600'
                    }`}
                  >
                    FLEXIBLE (Rotational)
                  </button>
                  <button
                    type="button"
                    onClick={() => setFormData({ ...formData, policy_type: 'FIXED' })}
                    className={`py-2 px-3 rounded-xl border font-bold text-center transition ${
                      formData.policy_type === 'FIXED'
                        ? 'bg-teal-50 border-teal-500 text-teal-800 shadow-2xs'
                        : 'bg-slate-50 border-slate-200 text-slate-600'
                    }`}
                  >
                    FIXED (Designated Days)
                  </button>
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Off Days Per Week (0 - 7)</label>
                <input
                  type="number"
                  min="0"
                  max="7"
                  required
                  value={formData.offs_per_week}
                  onChange={(e) => setFormData({ ...formData, offs_per_week: parseInt(e.target.value) || 0 })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                />
              </div>

              {formData.policy_type === 'FIXED' && (
                <div>
                  <label className="block text-slate-600 font-semibold mb-2">Select Fixed Rest Days</label>
                  <div className="grid grid-cols-7 gap-1.5 text-center">
                    {weekdayLabels.map((lbl, idx) => (
                      <button
                        key={lbl}
                        type="button"
                        onClick={() => handleToggleWeekday(idx)}
                        className={`py-2 px-1 rounded-lg text-[11px] font-bold border transition ${
                          formData.fixed_weekdays.includes(idx)
                            ? 'bg-teal-600 text-white border-teal-600 shadow-2xs'
                            : 'bg-slate-50 text-slate-400 border-slate-200 hover:bg-slate-100'
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
              )}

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
                  {submitting ? 'Saving...' : 'Update Policy'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

