import React, { useState, useEffect } from 'react';
import {
  Clock, Search, Plus, Filter, Edit, Trash2, X, Moon, Sun, CheckCircle2, XCircle
} from 'lucide-react';
import {
  getShifts, createShift, updateShift, toggleShiftStatus, deleteShift, Shift
} from '../../api/scheduling';
import { useAuth } from '../../context/AuthContext';

export const ShiftsView: React.FC = () => {
  const { canWrite } = useAuth();
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [loading, setLoading] = useState(true);

  // Modals
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingShift, setEditingShift] = useState<Shift | null>(null);
  const [formData, setFormData] = useState({
    shift_code: '',
    shift_name: '',
    start_time: '09:00:00',
    end_time: '18:00:00',
    break_minutes: 60,
    is_active: true
  });
  const [submitting, setSubmitting] = useState(false);

  const fetchShifts = async () => {
    setLoading(true);
    try {
      const data = await getShifts();
      setShifts(data);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchShifts();
  }, []);

  const handleOpenCreate = () => {
    setEditingShift(null);
    setFormData({
      shift_code: '',
      shift_name: '',
      start_time: '09:00:00',
      end_time: '18:00:00',
      break_minutes: 60,
      is_active: true
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (s: Shift) => {
    setEditingShift(s);
    setFormData({
      shift_code: s.shift_code,
      shift_name: s.shift_name,
      start_time: s.start_time,
      end_time: s.end_time,
      break_minutes: s.break_minutes,
      is_active: s.is_active
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (editingShift) {
        await updateShift(editingShift.shift_id, formData);
      } else {
        await createShift(formData);
      }
      setIsModalOpen(false);
      fetchShifts();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save shift.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggleStatus = async (s: Shift) => {
    try {
      await toggleShiftStatus(s.shift_id, !s.is_active);
      fetchShifts();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to toggle shift status.');
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Delete shift ${id}?`)) return;
    try {
      await deleteShift(id);
      fetchShifts();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete shift.');
    }
  };

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Clock className="w-5 h-5 text-teal-600" />
            Shift Management
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Operational shifts, timing windows, overnight calculations, and break allowances ({shifts.length} active)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Shift
          </button>
        )}
      </div>

      {/* Shift Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {shifts.map(s => (
          <div
            key={s.shift_id}
            className={`p-5 rounded-2xl border transition shadow-xs flex flex-col justify-between ${
              s.is_active ? 'bg-white border-slate-200/80 hover:border-slate-300' : 'bg-slate-50/60 border-slate-200 opacity-70'
            }`}
          >
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="px-2.5 py-0.5 rounded-lg bg-slate-100 text-slate-800 font-mono font-bold text-xs">
                  {s.shift_code}
                </span>
                <div className="flex items-center gap-1.5">
                  {s.is_overnight && (
                    <span className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-700 text-[10px] font-bold">
                      <Moon className="w-3 h-3" />
                      Overnight
                    </span>
                  )}
                  <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                    s.is_active ? 'bg-teal-50 text-teal-700' : 'bg-slate-200 text-slate-600'
                  }`}>
                    {s.is_active ? 'Active' : 'Inactive'}
                  </span>
                </div>
              </div>

              <div>
                <h3 className="text-sm font-bold text-slate-900">{s.shift_name}</h3>
                <p className="text-[11px] text-slate-400 font-mono">{s.shift_id}</p>
              </div>

              <div className="p-3 bg-slate-50 rounded-xl space-y-1.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Timing:</span>
                  <span className="font-mono font-bold text-slate-800">
                    {s.start_time.slice(0, 5)} → {s.end_time.slice(0, 5)}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Gross Duration:</span>
                  <span className="font-mono text-slate-700">{s.duration_minutes / 60} hrs</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Break Allowance:</span>
                  <span className="font-mono text-slate-700">{s.break_minutes} mins</span>
                </div>
                <div className="flex items-center justify-between pt-1 border-t border-slate-200/80">
                  <span className="font-semibold text-slate-700">Net Work Hours:</span>
                  <span className="font-mono font-bold text-teal-700 text-xs">
                    {Number(s.work_duration_hours).toFixed(1)} hrs
                  </span>
                </div>
              </div>
            </div>

            {canWrite && (
              <div className="flex items-center justify-between pt-3 mt-3 border-t border-slate-100">
                <button
                  onClick={() => handleToggleStatus(s)}
                  className="text-xs text-slate-500 hover:text-slate-800 font-semibold"
                >
                  {s.is_active ? 'Deactivate' : 'Activate'}
                </button>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => handleOpenEdit(s)}
                    className="p-1.5 text-slate-400 hover:text-teal-600 rounded-lg hover:bg-slate-100 transition"
                    title="Edit"
                  >
                    <Edit className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => handleDelete(s.shift_id)}
                    className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-slate-100 transition"
                    title="Delete"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                {editingShift ? `Edit Shift (${editingShift.shift_code})` : 'New Operational Shift'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Shift Code</label>
                  <input
                    type="text"
                    required
                    disabled={!!editingShift}
                    placeholder="e.g. NIGHT"
                    value={formData.shift_code}
                    onChange={(e) => setFormData({ ...formData, shift_code: e.target.value.toUpperCase() })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono font-bold uppercase disabled:opacity-60"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Shift Name</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Night Shift"
                    value={formData.shift_name}
                    onChange={(e) => setFormData({ ...formData, shift_name: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Start Time</label>
                  <input
                    type="time"
                    required
                    value={formData.start_time.slice(0, 5)}
                    onChange={(e) => setFormData({ ...formData, start_time: `${e.target.value}:00` })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono font-bold"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">End Time</label>
                  <input
                    type="time"
                    required
                    value={formData.end_time.slice(0, 5)}
                    onChange={(e) => setFormData({ ...formData, end_time: `${e.target.value}:00` })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono font-bold"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Break Minutes</label>
                <input
                  type="number"
                  min="0"
                  required
                  value={formData.break_minutes}
                  onChange={(e) => setFormData({ ...formData, break_minutes: parseInt(e.target.value) || 0 })}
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
                  {submitting ? 'Saving...' : editingShift ? 'Update Shift' : 'Create Shift'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

