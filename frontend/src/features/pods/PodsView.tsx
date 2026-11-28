import React, { useState, useEffect } from 'react';
import {
  Layers,
  Users,
  Plus,
  Edit2,
  X,
  UserCheck,
  Shield,
  CheckCircle2,
  AlertCircle
} from 'lucide-react';
import {
  fetchPods,
  fetchPodDetail,
  createPod,
  updatePod,
  fetchEmployees,
  Pod,
  PodDetail,
  Employee
} from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const PodsView: React.FC = () => {
  const { canWrite } = useAuth();
  const [pods, setPods] = useState<Pod[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);

  // Selected Pod Drawer
  const [selectedPod, setSelectedPod] = useState<PodDetail | null>(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);

  // Modal State
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingPod, setEditingPod] = useState<Pod | null>(null);
  const [formData, setFormData] = useState({
    pod_code: '',
    pod_name: '',
    lead_employee_id: '',
    description: '',
  });
  const [formError, setFormError] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const [podList, empList] = await Promise.all([
        fetchPods(),
        fetchEmployees({ limit: 100 }),
      ]);
      setPods(podList);
      setEmployees(empList.items);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleOpenDetail = async (podId: string) => {
    try {
      const detail = await fetchPodDetail(podId);
      setSelectedPod(detail);
      setIsDetailOpen(true);
    } catch (err) {
      console.error(err);
    }
  };

  const handleOpenEdit = (pod: Pod) => {
    setEditingPod(pod);
    setFormData({
      pod_code: pod.pod_code,
      pod_name: pod.pod_name,
      lead_employee_id: pod.lead_employee_id || '',
      description: pod.description || '',
    });
    setFormError(null);
    setIsModalOpen(true);
  };

  const handleSavePod = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionLoading(true);
    setFormError(null);
    try {
      if (editingPod) {
        await updatePod(editingPod.pod_id, formData);
      } else {
        await createPod(formData);
      }
      setIsModalOpen(false);
      loadData();
    } catch (err: any) {
      setFormError(err.response?.data?.detail || err.message || 'Operation failed');
    } finally {
      setActionLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Top Header Bar */}
      <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm flex items-center justify-between">
        <div>
          <h2 className="text-base font-bold text-[#111827]">Operational Pod Management</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            4 Operational Pods overseeing dedicated client operations, led by designated Pod Leads.
          </p>
        </div>
        {canWrite && (
          <button
            onClick={() => {
              setEditingPod(null);
              setFormData({
                pod_code: `POD0${pods.length + 1}`,
                pod_name: '',
                lead_employee_id: '',
                description: '',
              });
              setFormError(null);
              setIsModalOpen(true);
            }}
            className="inline-flex items-center space-x-2 px-4 py-2 rounded-xl bg-[#0D9488] hover:bg-teal-700 text-white text-xs font-semibold shadow-sm transition"
          >
            <Plus className="w-4 h-4" />
            <span>Create Pod</span>
          </button>
        )}
      </div>

      {/* Pods Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-5">
        {loading ? (
          <div className="col-span-4 text-center py-12 text-slate-400">Loading pods...</div>
        ) : (
          pods.map((pod) => (
            <div
              key={pod.pod_id}
              className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm hover:shadow-md hover:border-slate-300 transition flex flex-col justify-between space-y-4"
            >
              <div>
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold px-2.5 py-1 rounded-lg bg-teal-50 text-teal-700 border border-teal-200">
                    {pod.pod_code}
                  </span>
                  <div className="flex items-center space-x-1">
                    {canWrite && (
                      <button
                        onClick={() => handleOpenEdit(pod)}
                        className="p-1 rounded-lg text-slate-400 hover:text-blue-600 hover:bg-slate-100 transition"
                        title="Edit Pod"
                      >
                        <Edit2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                <h3 className="font-bold text-base text-[#111827] mt-3">{pod.pod_name}</h3>
                <p className="text-xs text-slate-500 mt-1 line-clamp-2">
                  {pod.description || 'Dedicated operations team overseeing client brands.'}
                </p>
              </div>

              <div className="space-y-3 pt-3 border-t border-slate-100 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-slate-400 font-medium">Pod Lead</span>
                  <span className="font-semibold text-slate-800 flex items-center space-x-1">
                    <UserCheck className="w-3.5 h-3.5 text-teal-600" />
                    <span>{pod.lead_name || 'Unassigned'}</span>
                  </span>
                </div>

                <div className="flex items-center justify-between">
                  <span className="text-slate-400 font-medium">Staff Members</span>
                  <span className="font-bold text-[#111827] bg-slate-100 px-2 py-0.5 rounded-md">
                    {pod.member_count} Employees
                  </span>
                </div>

                <button
                  onClick={() => handleOpenDetail(pod.pod_id)}
                  className="w-full mt-2 py-2 rounded-xl text-center text-xs font-semibold text-teal-700 bg-teal-50 hover:bg-teal-100 transition"
                >
                  View Team Roster
                </button>
              </div>
            </div>
          ))
        )}
      </div>

      {/* Pod Members Drawer */}
      {isDetailOpen && selectedPod && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/50 backdrop-blur-xs">
          <div className="w-full max-w-md bg-white h-full shadow-2xl flex flex-col p-6 animate-in slide-in-from-right duration-200">
            <div className="flex items-center justify-between pb-4 border-b border-slate-200">
              <div>
                <h3 className="font-bold text-base text-[#111827]">{selectedPod.pod_name}</h3>
                <span className="font-mono text-xs text-teal-700">{selectedPod.pod_code} &bull; Lead: {selectedPod.lead_name}</span>
              </div>
              <button onClick={() => setIsDetailOpen(false)} className="text-slate-400 hover:text-slate-600 p-1">
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto py-4 space-y-3">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Assigned Team Members ({selectedPod.members.length})
              </h4>
              {selectedPod.members.map((m) => (
                <div key={m.employee_id} className="p-3 bg-slate-50 rounded-xl border border-slate-200 flex items-center justify-between text-xs">
                  <div>
                    <span className="font-bold text-[#111827]">{m.first_name} {m.last_name || ''}</span>
                    <span className="font-mono text-slate-400 text-[11px] block">{m.employee_code} &bull; {m.email}</span>
                  </div>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
                    {m.employment_status}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Create / Edit Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 animate-in fade-in">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <h3 className="font-bold text-base text-[#111827]">
                {editingPod ? 'Edit Pod' : 'Create Operational Pod'}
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

            <form onSubmit={handleSavePod} className="mt-4 space-y-3 text-xs">
              <div>
                <label className="block text-slate-600 font-medium mb-1">Pod Code *</label>
                <input
                  type="text"
                  required
                  value={formData.pod_code}
                  onChange={(e) => setFormData({ ...formData, pod_code: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">Pod Name *</label>
                <input
                  type="text"
                  required
                  value={formData.pod_name}
                  onChange={(e) => setFormData({ ...formData, pod_name: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">Pod Lead</label>
                <select
                  value={formData.lead_employee_id}
                  onChange={(e) => setFormData({ ...formData, lead_employee_id: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                >
                  <option value="">Unassigned</option>
                  {employees.map(e => (
                    <option key={e.employee_id} value={e.employee_id}>
                      {e.first_name} {e.last_name || ''} ({e.employee_code})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">Description</label>
                <textarea
                  rows={3}
                  value={formData.description}
                  onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                />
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
                  {actionLoading ? 'Saving...' : editingPod ? 'Update' : 'Create'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

