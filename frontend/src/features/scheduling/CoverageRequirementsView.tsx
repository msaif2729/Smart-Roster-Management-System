import React, { useState, useEffect } from 'react';
import {
  Users, Search, Plus, Filter, AlertCircle, Edit, Trash2, X, Clock
} from 'lucide-react';
import {
  getCoverageRequirements, createCoverageRequirement, updateCoverageRequirement, deleteCoverageRequirement,
  CoverageRequirement
} from '../../api/scheduling';
import { getBrands, getProcesses, Brand, Process } from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const CoverageRequirementsView: React.FC = () => {
  const { canWrite } = useAuth();
  const [requirements, setRequirements] = useState<CoverageRequirement[]>([]);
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
  const [editingReq, setEditingReq] = useState<CoverageRequirement | null>(null);
  const [formData, setFormData] = useState({
    brand_id: '',
    process_id: '',
    minimum_staff: 1,
    maximum_staff: 2 as number | null,
    required_hours_per_employee: 1.0,
    effective_from: '2026-01-01',
    effective_to: '',
    is_active: true
  });
  const [submitting, setSubmitting] = useState(false);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [reqData, brandsData, procsData] = await Promise.all([
        getCoverageRequirements(),
        getBrands(),
        getProcesses()
      ]);
      setRequirements(reqData);
      setBrands(brandsData);
      setProcesses(procsData);
      setError(null);
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to load coverage requirements.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handleOpenCreate = () => {
    setEditingReq(null);
    setFormData({
      brand_id: brands[0]?.brand_id || '',
      process_id: processes[0]?.process_id || '',
      minimum_staff: 1,
      maximum_staff: 2,
      required_hours_per_employee: 1.0,
      effective_from: new Date().toISOString().split('T')[0],
      effective_to: '',
      is_active: true
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (req: CoverageRequirement) => {
    setEditingReq(req);
    setFormData({
      brand_id: req.brand_id,
      process_id: req.process_id,
      minimum_staff: req.minimum_staff,
      maximum_staff: req.maximum_staff ?? null,
      required_hours_per_employee: Number(req.required_hours_per_employee),
      effective_from: req.effective_from,
      effective_to: req.effective_to || '',
      is_active: req.is_active
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (formData.maximum_staff !== null && formData.maximum_staff < formData.minimum_staff) {
      alert(`Maximum staff (${formData.maximum_staff}) cannot be less than minimum staff (${formData.minimum_staff}).`);
      return;
    }

    setSubmitting(true);
    try {
      const payload: any = {
        ...formData,
        maximum_staff: formData.maximum_staff || null,
        effective_to: formData.effective_to ? formData.effective_to : null
      };

      if (editingReq) {
        await updateCoverageRequirement(editingReq.coverage_requirement_id, payload);
      } else {
        await createCoverageRequirement(payload);
      }
      setIsModalOpen(false);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save coverage requirement.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Are you sure you want to delete coverage requirement ${id}?`)) return;
    try {
      await deleteCoverageRequirement(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete coverage requirement.');
    }
  };

  const filteredRequirements = requirements.filter(r => {
    const bMatch = !brandFilter || r.brand_id === brandFilter;
    const pMatch = !processFilter || r.process_id === processFilter;
    const sMatch = !search ||
      (r.brand_name || '').toLowerCase().includes(search.toLowerCase()) ||
      (r.process_name || '').toLowerCase().includes(search.toLowerCase()) ||
      r.coverage_requirement_id.toLowerCase().includes(search.toLowerCase());
    return bMatch && pMatch && sMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Users className="w-5 h-5 text-teal-600" />
            Coverage Requirements
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Target employee staffing minimums & maximums per Brand and Process ({requirements.length} configured)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Coverage Requirement
          </button>
        )}
      </div>

      {/* Filter toolbar */}
      <div className="flex flex-wrap items-center gap-3 bg-white p-4 rounded-xl border border-slate-200/80 text-xs shadow-xs">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search by brand, process, or requirement ID..."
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
          <div className="p-12 text-center text-xs text-slate-400">Loading coverage requirements...</div>
        ) : filteredRequirements.length === 0 ? (
          <div className="p-12 text-center text-xs text-slate-400">No coverage requirements matching filters.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Requirement ID</th>
                  <th className="py-3 px-4">Brand</th>
                  <th className="py-3 px-4">Process</th>
                  <th className="py-3 px-4 text-center">Staff Range</th>
                  <th className="py-3 px-4">Required Hours / Emp</th>
                  <th className="py-3 px-4">Effective Span</th>
                  <th className="py-3 px-4">Status</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filteredRequirements.map((req) => (
                  <tr key={req.coverage_requirement_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{req.coverage_requirement_id}</td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-900">{req.brand_name || req.brand_id}</span>
                      <span className="block text-[10px] text-slate-400 font-mono">{req.brand_id}</span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-medium">
                        {req.process_name || req.process_id}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-teal-50 border border-teal-200 text-teal-800 font-bold">
                        <span>Min: {req.minimum_staff}</span>
                        <span className="text-teal-400">|</span>
                        <span>Max: {req.maximum_staff ?? '∞'}</span>
                      </div>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-100 font-mono text-slate-700">
                        <Clock className="w-3 h-3 text-slate-400" />
                        {Number(req.required_hours_per_employee).toFixed(1)} hrs
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-slate-500 font-mono text-[11px]">
                      {req.effective_from} → {req.effective_to || 'Indefinite'}
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                        req.is_active ? 'bg-teal-50 text-teal-700' : 'bg-slate-100 text-slate-500'
                      }`}>
                        {req.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => handleOpenEdit(req)}
                            className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                            title="Edit Requirement"
                          >
                            <Edit className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(req.coverage_requirement_id)}
                            className="p-1 text-slate-400 hover:text-rose-600 rounded hover:bg-slate-100 transition"
                            title="Delete Requirement"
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
                {editingReq ? `Edit Coverage Requirement (${editingReq.coverage_requirement_id})` : 'New Coverage Requirement'}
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
                    disabled={!!editingReq}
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
                    disabled={!!editingReq}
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

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Minimum Staff</label>
                  <input
                    type="number"
                    min="0"
                    required
                    value={formData.minimum_staff}
                    onChange={(e) => setFormData({ ...formData, minimum_staff: parseInt(e.target.value) || 0 })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Maximum Staff (Optional)</label>
                  <input
                    type="number"
                    min={formData.minimum_staff}
                    value={formData.maximum_staff ?? ''}
                    onChange={(e) => setFormData({ ...formData, maximum_staff: e.target.value ? parseInt(e.target.value) : null })}
                    placeholder="Leave empty for unconstrained"
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Required Hours Per Employee</label>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  required
                  value={formData.required_hours_per_employee}
                  onChange={(e) => setFormData({ ...formData, required_hours_per_employee: parseFloat(e.target.value) || 0 })}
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
                  {submitting ? 'Saving...' : editingReq ? 'Update Requirement' : 'Create Requirement'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

