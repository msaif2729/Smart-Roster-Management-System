import React, { useState, useEffect } from 'react';
import {
  Activity, Search, Plus, Filter, Calendar, AlertCircle,
  CheckCircle2, XCircle, Edit, Trash2, X
} from 'lucide-react';
import {
  getWorkingRules, createWorkingRule, updateWorkingRule, deleteWorkingRule,
  ProcessWorkingRule
} from '../../api/scheduling';
import { getBrands, getProcesses, Brand, Process } from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const WorkingRulesView: React.FC = () => {
  const { canWrite } = useAuth();
  const [rules, setRules] = useState<ProcessWorkingRule[]>([]);
  const [brands, setBrands] = useState<Brand[]>([]);
  const [processes, setProcesses] = useState<Process[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState('');
  const [brandFilter, setBrandFilter] = useState('');
  const [processFilter, setProcessFilter] = useState('');

  // Modal State
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingRule, setEditingRule] = useState<ProcessWorkingRule | null>(null);
  const [formData, setFormData] = useState({
    brand_id: '',
    process_id: '',
    monday: true,
    tuesday: true,
    wednesday: true,
    thursday: true,
    friday: true,
    saturday: false,
    sunday: false,
    public_holiday_policy: 'CLOSED' as 'WORK' | 'CLOSED',
    effective_from: '2026-01-01',
    effective_to: '',
    is_active: true
  });
  const [submitting, setSubmitting] = useState(false);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [rulesData, brandsData, procsData] = await Promise.all([
        getWorkingRules(),
        getBrands(),
        getProcesses()
      ]);
      setRules(rulesData);
      setBrands(brandsData);
      setProcesses(procsData);
      setError(null);
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to load working rules.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handleOpenCreate = () => {
    setEditingRule(null);
    setFormData({
      brand_id: brands[0]?.brand_id || '',
      process_id: processes[0]?.process_id || '',
      monday: true,
      tuesday: true,
      wednesday: true,
      thursday: true,
      friday: true,
      saturday: false,
      sunday: false,
      public_holiday_policy: 'CLOSED',
      effective_from: new Date().toISOString().split('T')[0],
      effective_to: '',
      is_active: true
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (rule: ProcessWorkingRule) => {
    setEditingRule(rule);
    setFormData({
      brand_id: rule.brand_id,
      process_id: rule.process_id,
      monday: rule.monday,
      tuesday: rule.tuesday,
      wednesday: rule.wednesday,
      thursday: rule.thursday,
      friday: rule.friday,
      saturday: rule.saturday,
      sunday: rule.sunday,
      public_holiday_policy: rule.public_holiday_policy,
      effective_from: rule.effective_from,
      effective_to: rule.effective_to || '',
      is_active: rule.is_active
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const payload: any = {
        ...formData,
        effective_to: formData.effective_to ? formData.effective_to : null
      };

      if (editingRule) {
        await updateWorkingRule(editingRule.working_rule_id, payload);
      } else {
        await createWorkingRule(payload);
      }
      setIsModalOpen(false);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save working rule.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Are you sure you want to delete working rule ${id}?`)) return;
    try {
      await deleteWorkingRule(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete working rule.');
    }
  };

  const filteredRules = rules.filter(r => {
    const bMatch = !brandFilter || r.brand_id === brandFilter;
    const pMatch = !processFilter || r.process_id === processFilter;
    const sMatch = !search ||
      (r.brand_name || '').toLowerCase().includes(search.toLowerCase()) ||
      (r.process_name || '').toLowerCase().includes(search.toLowerCase()) ||
      r.working_rule_id.toLowerCase().includes(search.toLowerCase());
    return bMatch && pMatch && sMatch;
  });

  const days = [
    { key: 'monday', label: 'M' },
    { key: 'tuesday', label: 'T' },
    { key: 'wednesday', label: 'W' },
    { key: 'thursday', label: 'T' },
    { key: 'friday', label: 'F' },
    { key: 'saturday', label: 'S' },
    { key: 'sunday', label: 'S' },
  ];

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Activity className="w-5 h-5 text-teal-600" />
            Process Working Rules
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Operating days & holiday policies for 20 Brands across 4 operational processes ({rules.length} configured)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Working Rule
          </button>
        )}
      </div>

      {/* Filter toolbar */}
      <div className="flex flex-wrap items-center gap-3 bg-white p-4 rounded-xl border border-slate-200/80 text-xs shadow-xs">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search by brand, process, or rule ID..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 placeholder-slate-400 focus:outline-none focus:border-teal-500"
          />
        </div>

        <select
          value={brandFilter}
          onChange={(e) => setBrandFilter(e.target.value)}
          className="px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 focus:outline-none focus:border-teal-500"
        >
          <option value="">All Brands ({brands.length})</option>
          {brands.map(b => (
            <option key={b.brand_id} value={b.brand_id}>{b.brand_code} – {b.brand_name}</option>
          ))}
        </select>

        <select
          value={processFilter}
          onChange={(e) => setProcessFilter(e.target.value)}
          className="px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 focus:outline-none focus:border-teal-500"
        >
          <option value="">All Processes ({processes.length})</option>
          {processes.map(p => (
            <option key={p.process_id} value={p.process_id}>{p.process_name}</option>
          ))}
        </select>
      </div>

      {/* Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading working rules...</div>
        ) : filteredRules.length === 0 ? (
          <div className="p-12 text-center text-xs text-slate-400">No working rules matching the current filters.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Rule ID</th>
                  <th className="py-3 px-4">Brand</th>
                  <th className="py-3 px-4">Process</th>
                  <th className="py-3 px-4">Operating Days (M-S)</th>
                  <th className="py-3 px-4">Holiday Policy</th>
                  <th className="py-3 px-4">Effective Span</th>
                  <th className="py-3 px-4">Status</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filteredRules.map((rule) => (
                  <tr key={rule.working_rule_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{rule.working_rule_id}</td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-900">{rule.brand_name || rule.brand_id}</span>
                      <span className="block text-[10px] text-slate-400 font-mono">{rule.brand_id}</span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-medium">
                        {rule.process_name || rule.process_id}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="flex items-center gap-1">
                        {days.map((d) => {
                          const active = (rule as any)[d.key];
                          return (
                            <span
                              key={d.key}
                              className={`w-5 h-5 flex items-center justify-center rounded text-[10px] font-bold ${
                                active
                                  ? 'bg-teal-600 text-white shadow-2xs'
                                  : 'bg-slate-100 text-slate-300'
                              }`}
                              title={`${d.key.toUpperCase()}: ${active ? 'Active' : 'Closed'}`}
                            >
                              {d.label}
                            </span>
                          );
                        })}
                      </div>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold ${
                        rule.public_holiday_policy === 'WORK'
                          ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                          : 'bg-rose-50 text-rose-700 border border-rose-200'
                      }`}>
                        {rule.public_holiday_policy}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-slate-500 font-mono text-[11px]">
                      {rule.effective_from} → {rule.effective_to || 'Indefinite'}
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                        rule.is_active ? 'bg-teal-50 text-teal-700' : 'bg-slate-100 text-slate-500'
                      }`}>
                        {rule.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => handleOpenEdit(rule)}
                            className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                            title="Edit Rule"
                          >
                            <Edit className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(rule.working_rule_id)}
                            className="p-1 text-slate-400 hover:text-rose-600 rounded hover:bg-slate-100 transition"
                            title="Delete Rule"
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
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                {editingRule ? `Edit Working Rule (${editingRule.working_rule_id})` : 'New Process Working Rule'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Brand</label>
                  <select
                    disabled={!!editingRule}
                    value={formData.brand_id}
                    onChange={(e) => setFormData({ ...formData, brand_id: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 disabled:opacity-60"
                  >
                    {brands.map(b => (
                      <option key={b.brand_id} value={b.brand_id}>{b.brand_code} – {b.brand_name}</option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Process</label>
                  <select
                    disabled={!!editingRule}
                    value={formData.process_id}
                    onChange={(e) => setFormData({ ...formData, process_id: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 disabled:opacity-60"
                  >
                    {processes.map(p => (
                      <option key={p.process_id} value={p.process_id}>{p.process_name}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-2">Operating Days</label>
                <div className="grid grid-cols-7 gap-1.5 text-center">
                  {[
                    { key: 'monday', label: 'Mon' },
                    { key: 'tuesday', label: 'Tue' },
                    { key: 'wednesday', label: 'Wed' },
                    { key: 'thursday', label: 'Thu' },
                    { key: 'friday', label: 'Fri' },
                    { key: 'saturday', label: 'Sat' },
                    { key: 'sunday', label: 'Sun' },
                  ].map(d => (
                    <button
                      key={d.key}
                      type="button"
                      onClick={() => setFormData({ ...formData, [d.key]: !(formData as any)[d.key] })}
                      className={`py-2 px-1 rounded-lg text-[11px] font-bold transition border ${
                        (formData as any)[d.key]
                          ? 'bg-teal-600 text-white border-teal-600 shadow-2xs'
                          : 'bg-slate-50 text-slate-400 border-slate-200 hover:bg-slate-100'
                      }`}
                    >
                      {d.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Holiday Policy</label>
                  <select
                    value={formData.public_holiday_policy}
                    onChange={(e) => setFormData({ ...formData, public_holiday_policy: e.target.value as any })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-semibold"
                  >
                    <option value="CLOSED">CLOSED (Process stops on holidays)</option>
                    <option value="WORK">WORK (Process operates on holidays)</option>
                  </select>
                </div>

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
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Effective To (Optional)</label>
                <input
                  type="date"
                  value={formData.effective_to}
                  onChange={(e) => setFormData({ ...formData, effective_to: e.target.value })}
                  placeholder="Leave empty for indefinite"
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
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
                  {submitting ? 'Saving...' : editingRule ? 'Update Rule' : 'Create Rule'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

