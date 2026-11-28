import React, { useState, useEffect } from 'react';
import {
  Clock, Search, Plus, Filter, CheckCircle2, XCircle, AlertCircle, Edit, Trash2, X, Check, Ban, Calendar
} from 'lucide-react';
import {
  getLeaveRequests, createLeaveRequest, updateLeaveRequest, approveLeaveRequest,
  rejectLeaveRequest, deleteLeaveRequest, LeaveRequest
} from '../../api/scheduling';
import { getEmployees, Employee } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { usePlanningPeriod } from '../../context/PlanningPeriodContext';

export const LeaveRequestsView: React.FC = () => {
  const { canWrite } = useAuth();
  const { formattedPeriod, periodStartDate, periodEndDate } = usePlanningPeriod();
  const [requests, setRequests] = useState<LeaveRequest[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [filterTargetMonth, setFilterTargetMonth] = useState(false);

  // Modals
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingRequest, setEditingRequest] = useState<LeaveRequest | null>(null);
  const [formData, setFormData] = useState({
    employee_id: '',
    start_date: '',
    end_date: '',
    leave_type: 'PLANNED' as 'PLANNED' | 'SICK' | 'EMERGENCY' | 'OTHER',
    reason: ''
  });
  const [submitting, setSubmitting] = useState(false);

  // Rejection Dialog
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [rejectionReason, setRejectionReason] = useState('');

  const fetchData = async () => {
    setLoading(true);
    try {
      const [reqData, empsData] = await Promise.all([
        getLeaveRequests(),
        getEmployees()
      ]);
      setRequests(reqData);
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
    setEditingRequest(null);
    setFormData({
      employee_id: employees[0]?.employee_id || '',
      start_date: periodStartDate,
      end_date: periodStartDate,
      leave_type: 'PLANNED',
      reason: ''
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (r: LeaveRequest) => {
    setEditingRequest(r);
    setFormData({
      employee_id: r.employee_id,
      start_date: r.start_date,
      end_date: r.end_date,
      leave_type: r.leave_type as any,
      reason: r.reason || ''
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (formData.end_date < formData.start_date) {
      alert('End date must be greater than or equal to start date.');
      return;
    }

    setSubmitting(true);
    try {
      if (editingRequest) {
        await updateLeaveRequest(editingRequest.leave_request_id, formData);
      } else {
        await createLeaveRequest(formData);
      }
      setIsModalOpen(false);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to submit leave request.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleApprove = async (id: string) => {
    if (!window.confirm(`Approve leave request ${id}? This will block roster assignments on these dates.`)) return;
    try {
      await approveLeaveRequest(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to approve leave request.');
    }
  };

  const handleConfirmReject = async () => {
    if (!rejectingId) return;
    try {
      await rejectLeaveRequest(rejectingId, rejectionReason);
      setRejectingId(null);
      setRejectionReason('');
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to reject leave request.');
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Delete leave request ${id}?`)) return;
    try {
      await deleteLeaveRequest(id);
      fetchData();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete leave request.');
    }
  };

  const filtered = requests.filter(r => {
    const sMatch = !statusFilter || r.status === statusFilter;
    const tMatch = !typeFilter || r.leave_type === typeFilter;
    const qMatch = !search ||
      r.employee_id.toLowerCase().includes(search.toLowerCase()) ||
      (r.employee_name || '').toLowerCase().includes(search.toLowerCase()) ||
      r.leave_request_id.toLowerCase().includes(search.toLowerCase());
    const mMatch = !filterTargetMonth || (r.start_date <= periodEndDate && r.end_date >= periodStartDate);
    return sMatch && tMatch && qMatch && mMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <Clock className="w-5 h-5 text-teal-600" />
            Leave Management
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Employee planned, sick, and emergency leaves with manager approval workflows ({requests.length} total)
          </p>
        </div>

        {canWrite && (
          <button
            onClick={handleOpenCreate}
            className="flex items-center gap-2 px-4 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            New Leave Request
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
            title={`Toggle filtering leaves active during ${formattedPeriod}`}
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
          </select>

          <select
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 font-semibold focus:outline-none focus:border-teal-500"
          >
            <option value="">All Types</option>
            <option value="PLANNED">Planned</option>
            <option value="SICK">Sick</option>
            <option value="EMERGENCY">Emergency</option>
            <option value="OTHER">Other</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading leave requests...</div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center text-xs text-slate-400">No leave requests matching filters.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Request ID</th>
                  <th className="py-3 px-4">Employee</th>
                  <th className="py-3 px-4">Leave Type</th>
                  <th className="py-3 px-4">Duration & Span</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Approval Details</th>
                  <th className="py-3 px-4">Reason</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filtered.map(r => (
                  <tr key={r.leave_request_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{r.leave_request_id}</td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-900 block">{r.employee_name || r.employee_id}</span>
                      <span className="text-[10px] text-slate-400 font-mono block">{r.employee_id}</span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-bold text-[10px]">
                        {r.leave_type}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="font-mono text-slate-800 text-[11px]">
                        {r.start_date} → {r.end_date}
                      </div>
                      <span className="text-[10px] text-slate-400">Requested: {r.requested_at}</span>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                        r.status === 'APPROVED'
                          ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                          : r.status === 'PENDING'
                          ? 'bg-amber-50 text-amber-700 border border-amber-200'
                          : 'bg-rose-50 text-rose-700 border border-rose-200'
                      }`}>
                        {r.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-[11px]">
                      {r.status === 'PENDING' ? (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-100 text-slate-600 text-[10px] font-semibold border border-slate-200">
                          <Clock className="w-3 h-3 text-amber-500" />
                          Pending Review
                        </span>
                      ) : (
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="text-slate-900 font-bold">
                              {r.approver_name || r.approver_username || r.approved_by || (r.status === 'APPROVED' ? 'Approved' : 'Rejected')}
                            </span>
                            {r.approver_role && (
                              <span className={`px-1.5 py-0.5 rounded text-[9px] font-extrabold uppercase tracking-wider ${
                                r.approver_role === 'ADMIN'
                                  ? 'bg-purple-100 text-purple-700 border border-purple-200'
                                  : 'bg-teal-100 text-teal-700 border border-teal-200'
                              }`}>
                                {r.approver_role}
                              </span>
                            )}
                          </div>
                          {r.approver_username && (
                            <div className="text-[10px] text-slate-400 font-mono">@{r.approver_username}</div>
                          )}
                          {r.decided_at && (
                            <div className="text-[10px] text-slate-400 flex items-center gap-1">
                              <span>Decided:</span>
                              <span className="font-mono text-slate-600">{new Date(r.decided_at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}</span>
                            </div>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="py-3.5 px-4 text-slate-600 max-w-xs truncate" title={r.reason || ''}>
                      {r.reason || '—'}
                    </td>
                    {canWrite && (
                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          {r.status === 'PENDING' && (
                            <>
                              <button
                                onClick={() => handleApprove(r.leave_request_id)}
                                className="p-1 text-emerald-600 hover:text-emerald-700 rounded hover:bg-emerald-50 transition"
                                title="Approve Leave"
                              >
                                <Check className="w-4 h-4" />
                              </button>
                              <button
                                onClick={() => { setRejectingId(r.leave_request_id); setRejectionReason(''); }}
                                className="p-1 text-rose-500 hover:text-rose-600 rounded hover:bg-rose-50 transition"
                                title="Reject Leave"
                              >
                                <Ban className="w-4 h-4" />
                              </button>
                              <button
                                onClick={() => handleOpenEdit(r)}
                                className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                                title="Edit"
                              >
                                <Edit className="w-3.5 h-3.5" />
                              </button>
                            </>
                          )}
                          <button
                            onClick={() => handleDelete(r.leave_request_id)}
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

      {/* Create / Edit Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                {editingRequest ? `Edit Leave Request (${editingRequest.leave_request_id})` : 'New Leave Request'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Employee</label>
                <select
                  disabled={!!editingRequest}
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
                <label className="block text-slate-600 font-semibold mb-1">Leave Type</label>
                <select
                  value={formData.leave_type}
                  onChange={(e) => setFormData({ ...formData, leave_type: e.target.value as any })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-bold"
                >
                  <option value="PLANNED">PLANNED (Vacation, Personal)</option>
                  <option value="SICK">SICK (Medical, Health)</option>
                  <option value="EMERGENCY">EMERGENCY (Family, Urgent)</option>
                  <option value="OTHER">OTHER</option>
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Start Date</label>
                  <input
                    type="date"
                    required
                    value={formData.start_date}
                    onChange={(e) => setFormData({ ...formData, start_date: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">End Date</label>
                  <input
                    type="date"
                    required
                    min={formData.start_date}
                    value={formData.end_date}
                    onChange={(e) => setFormData({ ...formData, end_date: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-semibold mb-1">Reason / Justification</label>
                <textarea
                  rows={2}
                  placeholder="Provide context for approval..."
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
                  {submitting ? 'Saving...' : editingRequest ? 'Update Request' : 'Submit Request'}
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
            <h3 className="text-sm font-bold text-slate-900">Reject Leave Request ({rejectingId})</h3>
            <p className="text-xs text-slate-500">Provide an optional reason for the rejection:</p>
            <textarea
              rows={3}
              placeholder="e.g. Critical coverage shortage during promotional launch"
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

