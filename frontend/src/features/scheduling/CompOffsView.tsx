import React, { useState, useEffect } from 'react';
import {
  Award, Search, Plus, Filter, CheckCircle2, XCircle, AlertCircle, Edit, Trash2, X, Check, Ban, Clock, Calendar
} from 'lucide-react';
import {
  getCompOffs, createCompOff, updateCompOff, approveCompOff, rejectCompOff, deleteCompOff, CompOff
} from '../../api/scheduling';
import { getEmployees, Employee } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { usePlanningPeriod } from '../../context/PlanningPeriodContext';

export const CompOffsView: React.FC = () => {
  const { canWrite } = useAuth();
  const { formattedPeriod, periodStartDate, periodEndDate } = usePlanningPeriod();
  const [compOffs, setCompOffs] = useState<CompOff[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [filterTargetMonth, setFilterTargetMonth] = useState(false);

  // Modals
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingCo, setEditingCo] = useState<CompOff | null>(null);
  const [formData, setFormData] = useState({
    employee_id: '',
    comp_off_date: '',
    earned_date: '',
    reason: ''
  });
  const [submitting, setSubmitting] = useState(false);

  // Reject Modal
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [rejectionReason, setRejectionReason] = useState('');

  const fetchData = async () => {
    setLoading(true);
    try {
      const [coData, empsData] = await Promise.all([
        getCompOffs(),
        getEmployees()
      ]);
      setCompOffs(coData);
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
    setEditingCo(null);
    setFormData({
      employee_id: employees[0]?.employee_id || '',
      comp_off_date: periodStartDate,
      earned_date: periodStartDate,
      reason: ''
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (co: CompOff) => {
    setEditingCo(co);
    setFormData({
      employee_id: co.employee_id,
      comp_off_date: co.comp_off_date,
      earned_date: co.earned_date || '',
      reason: co.reason || ''
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const payload = {
        ...formData,
        earned_date: formData.earned_date || null
      };

      if (editingCo) {
        await updateCompOff(editingCo.comp_off_id, payload);
      } else {
        await createCompOff(payload);
      }
      setIsModalOpen(false);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save comp-off.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleApprove = async (id: string) => {
    if (!window.confirm(`Approve comp-off ${id}? This will mark employee unavailable on this date.`)) return;
    try {
      await approveCompOff(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to approve comp-off.');
    }
  };

  const handleConfirmReject = async () => {
    if (!rejectingId) return;
    try {
      await rejectCompOff(rejectingId, rejectionReason);
      setRejectingId(null);
      setRejectionReason('');
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to reject comp-off.');
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Delete comp-off record ${id}?`)) return;
    try {
      await deleteCompOff(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete comp-off.');
    }
  };

  const filtered = compOffs.filter(c => {
    const sMatch = !statusFilter || c.status === statusFilter;
    const qMatch = !search ||
      c.employee_id.toLowerCase().includes(search.toLowerCase()) ||
      (c.employee_name || '').toLowerCase().includes(search.toLowerCase()) ||
      c.comp_off_id.toLowerCase().includes(search.toLowerCase());
    const mMatch = !filterTargetMonth || (c.comp_off_date >= periodStartDate && c.comp_off_date <= periodEndDate);
    return sMatch && qMatch && mMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Award className="w-5 h-5 text-teal-600" />
            Comp-Off Management
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Compensatory off ledger earned from holiday or weekly-off shifts ({compOffs.length} total records)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Add Comp-Off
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
            title={`Toggle filtering comp-offs in ${formattedPeriod}`}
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
            <option value="PENDING">PENDING</option>
            <option value="APPROVED">APPROVED</option>
            <option value="REJECTED">REJECTED</option>
            <option value="USED">USED</option>
            <option value="EXPIRED">EXPIRED</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading comp-offs...</div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center text-xs text-slate-400">No comp-off records matching filters.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Comp-Off ID</th>
                  <th className="py-3 px-4">Employee</th>
                  <th className="py-3 px-4">Avail Date</th>
                  <th className="py-3 px-4">Earned Date</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Approved By</th>
                  <th className="py-3 px-4">Reason</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filtered.map(co => (
                  <tr key={co.comp_off_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{co.comp_off_id}</td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-900 block">{co.employee_name || co.employee_id}</span>
                      <span className="text-[10px] text-slate-400 font-mono block">{co.employee_id}</span>
                    </td>
                    <td className="py-3.5 px-4 font-mono font-bold text-teal-800 text-[11px]">{co.comp_off_date}</td>
                    <td className="py-3.5 px-4 font-mono text-slate-500 text-[11px]">{co.earned_date || '—'}</td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                        co.status === 'APPROVED'
                          ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                          : co.status === 'PENDING'
                          ? 'bg-amber-50 text-amber-700 border border-amber-200'
                          : 'bg-rose-50 text-rose-700 border border-rose-200'
                      }`}>
                        {co.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-[11px]">
                      {co.status === 'PENDING' ? (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-100 text-slate-600 text-[10px] font-semibold border border-slate-200">
                          <Clock className="w-3 h-3 text-amber-500" />
                          Pending Review
                        </span>
                      ) : (
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="text-slate-900 font-bold">
                              {co.approver_name || co.approver_username || co.approved_by || (co.status === 'APPROVED' ? 'Approved' : 'Rejected')}
                            </span>
                            {co.approver_role && (
                              <span className={`px-1.5 py-0.5 rounded text-[9px] font-extrabold uppercase tracking-wider ${
                                co.approver_role === 'ADMIN'
                                  ? 'bg-purple-100 text-purple-700 border border-purple-200'
                                  : 'bg-teal-100 text-teal-700 border border-teal-200'
                              }`}>
                                {co.approver_role}
                              </span>
                            )}
                          </div>
                          {co.approver_username && (
                            <div className="text-[10px] text-slate-400 font-mono">@{co.approver_username}</div>
                          )}
                          {co.decided_at && (
                            <div className="text-[10px] text-slate-400 flex items-center gap-1">
                              <span>Decided:</span>
                              <span className="font-mono text-slate-600">{new Date(co.decided_at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}</span>
                            </div>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="py-3.5 px-4 text-slate-600 max-w-xs truncate" title={co.reason || ''}>
                      {co.reason || '—'}
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          {co.status === 'PENDING' && (
                            <>
                              <button
                                onClick={() => handleApprove(co.comp_off_id)}
                                className="p-1 text-emerald-600 hover:text-emerald-700 rounded hover:bg-emerald-50 transition"
                                title="Approve Comp-Off"
                              >
                                <Check className="w-4 h-4" />
                              </button>
                              <button
                                onClick={() => { setRejectingId(co.comp_off_id); setRejectionReason(''); }}
                                className="p-1 text-rose-500 hover:text-rose-600 rounded hover:bg-rose-50 transition"
                                title="Reject Comp-Off"
                              >
                                <Ban className="w-4 h-4" />
                              </button>
                              <button
                                onClick={() => handleOpenEdit(co)}
                                className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                                title="Edit"
                              >
                                <Edit className="w-3.5 h-3.5" />
                              </button>
                            </>
                          )}
                          <button
                            onClick={() => handleDelete(co.comp_off_id)}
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
                {editingCo ? `Edit Comp-Off (${editingCo.comp_off_id})` : 'New Comp-Off Record'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Employee</label>
                <select
                  disabled={!!editingCo}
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
                  <label className="block text-slate-600 font-semibold mb-1">Comp-Off Date (To Avail)</label>
                  <input
                    type="date"
                    required
                    value={formData.comp_off_date}
                    onChange={(e) => setFormData({ ...formData, comp_off_date: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Earned Date (Worked Shift)</label>
                  <input
                    type="date"
                    value={formData.earned_date}
                    onChange={(e) => setFormData({ ...formData, earned_date: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Reason / Justification</label>
                <input
                  type="text"
                  placeholder="e.g. Worked extra weekend shift during critical surge"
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
                  {submitting ? 'Saving...' : editingCo ? 'Update Record' : 'Record Comp-Off'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Reject Modal */}
      {rejectingId && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-sm w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <h3 className="text-sm font-bold text-slate-900">Reject Comp-Off ({rejectingId})</h3>
            <p className="text-xs text-slate-500">Provide an optional reason for the rejection:</p>
            <textarea
              rows={3}
              placeholder="e.g. Overtime already compensated via payroll"
              value={rejectionReason}
              onChange={(e) => setRejectionReason(e.target.value)}
              className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-xs text-slate-800"
            />
            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setRejectingId(null)}
                className="px-3 py-1.5 border border-slate-200 rounded-xl text-xs text-slate-600 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmReject}
                className="px-3 py-1.5 bg-rose-600 hover:bg-rose-700 text-white rounded-xl text-xs font-bold transition"
              >
                Confirm Rejection
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

