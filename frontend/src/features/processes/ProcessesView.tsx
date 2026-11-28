import React, { useState, useEffect } from 'react';
import {
  Activity,
  Plus,
  Edit2,
  Clock,
  Users,
  CheckCircle2,
  X,
  AlertCircle
} from 'lucide-react';
import {
  fetchProcesses,
  createProcess,
  updateProcess,
  Process
} from '../../api/client';
import { useAuth } from '../../context/AuthContext';

export const ProcessesView: React.FC = () => {
  const { canWrite } = useAuth();
  const [processes, setProcesses] = useState<Process[]>([]);
  const [loading, setLoading] = useState(true);

  // Modal
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingProcess, setEditingProcess] = useState<Process | null>(null);
  const [formData, setFormData] = useState({
    process_code: '',
    process_name: '',
    description: '',
    default_daily_hours: 1.0,
    active: true,
  });
  const [formError, setFormError] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const data = await fetchProcesses();
      setProcesses(data);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleOpenEdit = (p: Process) => {
    setEditingProcess(p);
    setFormData({
      process_code: p.process_code,
      process_name: p.process_name,
      description: p.description || '',
      default_daily_hours: p.default_daily_hours,
      active: p.active,
    });
    setFormError(null);
    setIsModalOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionLoading(true);
    setFormError(null);
    try {
      if (editingProcess) {
        await updateProcess(editingProcess.process_id, formData);
      } else {
        await createProcess(formData);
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
          <h2 className="text-base font-bold text-[#111827]">Standard Operations Catalog</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            4 Core operational processes: Customer Support (CS), Abandoned Cart Conversions (ACC), NDR, Retention.
          </p>
        </div>
        {canWrite && (
          <button
            onClick={() => {
              setEditingProcess(null);
              setFormData({
                process_code: '',
                process_name: '',
                description: '',
                default_daily_hours: 1.0,
                active: true,
              });
              setFormError(null);
              setIsModalOpen(true);
            }}
            className="inline-flex items-center space-x-2 px-4 py-2 rounded-xl bg-[#0D9488] hover:bg-teal-700 text-white text-xs font-semibold shadow-sm transition"
          >
            <Plus className="w-4 h-4" />
            <span>Add Process</span>
          </button>
        )}
      </div>

      {/* Process Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-5">
        {loading ? (
          <div className="col-span-4 text-center py-10 text-slate-400">Loading processes...</div>
        ) : (
          processes.map((p) => (
            <div
              key={p.process_id}
              className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm hover:shadow-md hover:border-slate-300 transition flex flex-col justify-between space-y-4"
            >
              <div>
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold px-2.5 py-1 rounded-lg bg-teal-50 text-teal-700 border border-teal-200">
                    {p.process_code}
                  </span>
                  {canWrite && (
                    <button
                      onClick={() => handleOpenEdit(p)}
                      className="p-1 rounded-lg text-slate-400 hover:text-blue-600 hover:bg-slate-100 transition"
                    >
                      <Edit2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
                <h3 className="font-bold text-base text-[#111827] mt-3">{p.process_name}</h3>
                <p className="text-xs text-slate-500 mt-1 line-clamp-2">
                  {p.description || 'Core customer experience and operational workflow.'}
                </p>
              </div>

              <div className="pt-3 border-t border-slate-100 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-slate-400 font-medium">Daily Standard Hours</span>
                  <span className="font-semibold text-slate-800">{p.default_daily_hours}h / day</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400 font-medium">Qualified Headcount</span>
                  <span className="font-bold text-teal-700 bg-teal-50 px-2 py-0.5 rounded-md">
                    {p.qualified_employee_count} Employees
                  </span>
                </div>
              </div>
            </div>
          ))
        )}
      </div>

      {/* Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <h3 className="font-bold text-base text-[#111827]">
                {editingProcess ? 'Edit Process' : 'Create Process'}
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
              <div>
                <label className="block text-slate-600 font-medium mb-1">Process Code *</label>
                <input
                  type="text"
                  required
                  value={formData.process_code}
                  onChange={(e) => setFormData({ ...formData, process_code: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">Process Name *</label>
                <input
                  type="text"
                  required
                  value={formData.process_name}
                  onChange={(e) => setFormData({ ...formData, process_name: e.target.value })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">Default Daily Hours</label>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  value={formData.default_daily_hours}
                  onChange={(e) => setFormData({ ...formData, default_daily_hours: parseFloat(e.target.value) })}
                  className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5"
                />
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
                  {actionLoading ? 'Saving...' : editingProcess ? 'Update' : 'Create'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

