import React, { useState, useEffect } from 'react';
import {
  Building2,
  Search,
  Plus,
  Edit2,
  Eye,
  CheckCircle2,
  XCircle,
  X,
  AlertCircle,
  Clock,
  Globe
} from 'lucide-react';
import {
  fetchBrands,
  fetchBrandDetail,
  createBrand,
  updateBrand,
  patchBrandStatus,
  Brand,
  BrandDetail
} from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const BrandsView: React.FC = () => {
  const { canWrite } = useAuth();
  const [brands, setBrands] = useState<Brand[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);

  // Filters
  const [search, setSearch] = useState('');
  const [staffingFilter, setStaffingFilter] = useState('');
  const [activeFilter, setActiveFilter] = useState<boolean | undefined>(undefined);
  const [skip, setSkip] = useState(0);
  const limit = 20;

  // Modals & Drawer
  const [selectedBrand, setSelectedBrand] = useState<BrandDetail | null>(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingBrand, setEditingBrand] = useState<Brand | null>(null);

  const [formData, setFormData] = useState({
    brand_code: '',
    brand_name: '',
    staffing_type: 'SINGLE_PRIMARY',
    region_code: 'IN-MH',
    timezone: 'Asia/Kolkata',
    active: true,
    description: '',
  });

  const [formError, setFormError] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  const loadBrands = async () => {
    setLoading(true);
    try {
      const data = await fetchBrands({
        search: search || undefined,
        staffing_type: staffingFilter || undefined,
        active: activeFilter,
        skip,
        limit,
      });
      setBrands(data.items);
      setTotal(data.total);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadBrands();
  }, [search, staffingFilter, activeFilter, skip]);

  const handleOpenDetail = async (brandId: string) => {
    try {
      const detail = await fetchBrandDetail(brandId);
      setSelectedBrand(detail);
      setIsDetailOpen(true);
    } catch (err) {
      console.error(err);
    }
  };

  const handleOpenEdit = (brand: Brand) => {
    setEditingBrand(brand);
    setFormData({
      brand_code: brand.brand_code,
      brand_name: brand.brand_name,
      staffing_type: brand.staffing_type,
      region_code: brand.region_code,
      timezone: brand.timezone,
      active: brand.active,
      description: brand.description || '',
    });
    setFormError(null);
    setIsModalOpen(true);
  };

  const handleSaveBrand = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionLoading(true);
    setFormError(null);
    try {
      if (editingBrand) {
        await updateBrand(editingBrand.brand_id, formData);
      } else {
        await createBrand(formData);
      }
      setIsModalOpen(false);
      loadBrands();
    } catch (err: any) {
      setFormError(err.response?.data?.detail || err.message || 'Operation failed');
    } finally {
      setActionLoading(false);
    }
  };

  const handleToggleActive = async (brand: Brand) => {
    try {
      await patchBrandStatus(brand.brand_id, !brand.active);
      loadBrands();
    } catch (err) {
      console.error(err);
    }
  };

  return (
    <div className="space-y-6">
      {/* Top Filter Bar */}
      <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm flex flex-col sm:flex-row justify-between items-stretch sm:items-center gap-4">
        <div className="flex flex-1 flex-wrap items-center gap-3">
          <div className="relative min-w-[240px] flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              placeholder="Search brands by code or name..."
              value={search}
              onChange={(e) => { setSearch(e.target.value); setSkip(0); }}
              className="w-full text-xs bg-slate-50 border border-slate-200 rounded-xl pl-9 pr-3 py-2 text-slate-800 placeholder-slate-400 focus:outline-none focus:border-teal-500 focus:bg-white transition"
            />
          </div>

          <select
            value={staffingFilter}
            onChange={(e) => { setStaffingFilter(e.target.value); setSkip(0); }}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-slate-700 focus:outline-none focus:border-teal-500"
          >
            <option value="">All Staffing Types</option>
            <option value="SINGLE_PRIMARY">Single Primary (80%)</option>
            <option value="MULTI_PRIMARY">Multi Primary (20%)</option>
          </select>
        </div>

        {canWrite && (
          <button
            onClick={() => {
              setEditingBrand(null);
              setFormData({
                brand_code: `BRD-${String(total + 1).padStart(3, '0')}`,
                brand_name: '',
                staffing_type: 'SINGLE_PRIMARY',
                region_code: 'IN-MH',
                timezone: 'Asia/Kolkata',
                active: true,
                description: '',
              });
              setFormError(null);
              setIsModalOpen(true);
            }}
            className="inline-flex items-center space-x-2 px-4 py-2 rounded-xl bg-[#0D9488] hover:bg-teal-700 text-white text-xs font-semibold shadow-sm transition"
          >
            <Plus className="w-4 h-4" />
            <span>Add Brand</span>
          </button>
        )}
      </div>

      {/* Brands Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50/80 text-slate-500 font-semibold uppercase tracking-wider border-b border-slate-200">
              <tr>
                <th className="py-3 px-4">Brand Code</th>
                <th className="py-3 px-4">Brand Name</th>
                <th className="py-3 px-4">Staffing Classification</th>
                <th className="py-3 px-4">Assigned Staff</th>
                <th className="py-3 px-4">Region & Timezone</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={7} className="text-center py-10 text-slate-400">Loading brands from PostgreSQL...</td>
                </tr>
              ) : (
                brands.map((b) => (
                  <tr key={b.brand_id} className="hover:bg-slate-50/60 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-teal-700">{b.brand_code}</td>
                    <td className="py-3.5 px-4 font-bold text-[#111827]">{b.brand_name}</td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2.5 py-1 rounded-full text-[10px] font-bold tracking-wide uppercase border ${
                        b.staffing_type === 'SINGLE_PRIMARY'
                          ? 'bg-amber-50 text-amber-700 border-amber-200'
                          : 'bg-indigo-50 text-indigo-700 border-indigo-200'
                      }`}>
                        {b.staffing_type === 'SINGLE_PRIMARY' ? 'Single Primary (80%)' : 'Multi Primary'}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 font-medium text-slate-700">
                      {b.assigned_employee_count} Dedicated Resource(s)
                    </td>
                    <td className="py-3.5 px-4 text-slate-500 font-mono text-[11px]">
                      {b.region_code} &bull; {b.timezone}
                    </td>
                    <td className="py-3.5 px-4">
                      {canWrite ? (
                        <button
                          onClick={() => handleToggleActive(b)}
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold border transition ${
                            b.active
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              : 'bg-slate-100 text-slate-400 border-slate-200'
                          }`}
                        >
                          {b.active ? 'ACTIVE' : 'INACTIVE'}
                        </button>
                      ) : (
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                            b.active
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              : 'bg-slate-100 text-slate-400 border-slate-200'
                          }`}
                        >
                          {b.active ? 'ACTIVE' : 'INACTIVE'}
                        </span>
                      )}
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      <div className="flex items-center justify-end space-x-1.5">
                        <button
                          onClick={() => handleOpenDetail(b.brand_id)}
                          className="p-1.5 rounded-lg text-slate-500 hover:text-teal-700 hover:bg-teal-50 transition"
                          title="View Allocations"
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                        {canWrite && (
                          <button
                            onClick={() => handleOpenEdit(b)}
                            className="p-1.5 rounded-lg text-slate-500 hover:text-blue-700 hover:bg-blue-50 transition"
                            title="Edit Brand"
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
      </div>

      {/* Brand Detail Drawer */}
      {isDetailOpen && selectedBrand && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/50 backdrop-blur-xs">
          <div className="w-full max-w-lg bg-white h-full shadow-2xl flex flex-col p-6 animate-in slide-in-from-right duration-200">
            <div className="flex items-center justify-between pb-4 border-b border-slate-200">
              <div>
                <h3 className="font-bold text-base text-[#111827]">{selectedBrand.brand_name}</h3>
                <span className="font-mono text-xs text-teal-700">{selectedBrand.brand_code} &bull; {selectedBrand.staffing_type}</span>
              </div>
              <button onClick={() => setIsDetailOpen(false)} className="text-slate-400 hover:text-slate-600 p-1">
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto py-4 space-y-4">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Assigned Employees & Operational Processes ({selectedBrand.assignments.length})
              </h4>
              {selectedBrand.assignments.map(a => (
                <div key={a.assignment_id} className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs flex items-center justify-between">
                  <div>
                    <span className="font-bold text-[#111827]">Process: {a.process_code}</span>
                    <span className={`ml-2 px-2 py-0.5 rounded text-[10px] font-bold ${
                      a.assignment_type === 'PRIMARY'
                        ? 'bg-amber-50 text-amber-700 border border-amber-200'
                        : 'bg-indigo-50 text-indigo-700 border border-indigo-200'
                    }`}>
                      {a.assignment_type}
                    </span>
                    <span className="text-slate-400 block text-[10px] mt-1">Priority: {a.priority} &bull; Valid from: {a.valid_from}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <h3 className="font-bold text-base text-[#111827]">{editingBrand ? 'Edit Brand' : 'Create Brand'}</h3>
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

            <form onSubmit={handleSaveBrand} className="mt-4 space-y-3 text-xs">
              <div>
                <label className="block text-slate-600 font-medium mb-1">Brand Code *</label>
                <input
                  type="text"
                  required
                  value={formData.brand_code}
                  onChange={(e) => setFormData({ ...formData, brand_code: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">Brand Name *</label>
                <input
                  type="text"
                  required
                  value={formData.brand_name}
                  onChange={(e) => setFormData({ ...formData, brand_name: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">Staffing Classification</label>
                <select
                  value={formData.staffing_type}
                  onChange={(e) => setFormData({ ...formData, staffing_type: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                >
                  <option value="SINGLE_PRIMARY">Single Primary Resource (~80%)</option>
                  <option value="MULTI_PRIMARY">Multiple Primary Resources (~20%)</option>
                </select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Region Code</label>
                  <input
                    type="text"
                    value={formData.region_code}
                    onChange={(e) => setFormData({ ...formData, region_code: e.target.value })}
                    className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">Timezone</label>
                  <input
                    type="text"
                    value={formData.timezone}
                    onChange={(e) => setFormData({ ...formData, timezone: e.target.value })}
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
                  {actionLoading ? 'Saving...' : editingBrand ? 'Update' : 'Create'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

