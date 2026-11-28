import React, { useState, useEffect } from 'react';
import {
  CalendarDays, Calendar as CalendarIcon, Table as TableIcon, Plus, Upload,
  AlertTriangle, CheckCircle2, Search, Filter, Edit, Trash2, X, ChevronLeft, ChevronRight
} from 'lucide-react';
import {
  getHolidays, getHolidayRegions, checkHolidayCompleteness, createHoliday,
  updateHoliday, deleteHoliday, importHolidaysCSV, PublicHoliday, CompletenessReport
} from '../../api/scheduling';
import { useAuth } from '../../context/AuthContext';
import { usePlanningPeriod } from '../../context/PlanningPeriodContext';

export const HolidaysView: React.FC = () => {
  const { canWrite } = useAuth();
  const {
    year: currentYear,
    month: currentMonth,
    nextMonth: handleNextMonth,
    prevMonth: handlePrevMonth,
    monthName,
    setPeriod
  } = usePlanningPeriod();

  const [holidays, setHolidays] = useState<PublicHoliday[]>([]);
  const [regions, setRegions] = useState<string[]>(['IN-MH']);
  const [loading, setLoading] = useState(true);
  const [viewMode, setViewMode] = useState<'calendar' | 'table'>('calendar');

  // Filters & Calendar Navigation
  const [selectedRegion, setSelectedRegion] = useState<string>('IN-MH');
  const [search, setSearch] = useState('');
  const [completeness, setCompleteness] = useState<CompletenessReport | null>(null);

  // Modals
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingHoliday, setEditingHoliday] = useState<PublicHoliday | null>(null);
  const [formData, setFormData] = useState({
    holiday_name: '',
    holiday_date: '',
    region_code: 'IN-MH',
    is_active: true
  });
  const [submitting, setSubmitting] = useState(false);

  // CSV Import Modal
  const [isCsvModalOpen, setIsCsvModalOpen] = useState(false);
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvResult, setCsvResult] = useState<any | null>(null);
  const [importing, setImporting] = useState(false);

  const fetchHolidays = async () => {
    setLoading(true);
    try {
      const [hList, rList, compData] = await Promise.all([
        getHolidays({ region_code: selectedRegion || undefined }),
        getHolidayRegions(),
        checkHolidayCompleteness(currentYear, selectedRegion)
      ]);
      setHolidays(hList);
      if (rList.length > 0) setRegions(rList);
      setCompleteness(compData);
    } catch (err: any) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchHolidays();
  }, [currentYear, selectedRegion]);

  const handleOpenCreate = () => {
    setEditingHoliday(null);
    setFormData({
      holiday_name: '',
      holiday_date: `${currentYear}-${String(currentMonth).padStart(2, '0')}-01`,
      region_code: selectedRegion || 'IN-MH',
      is_active: true
    });
    setIsModalOpen(true);
  };

  const handleOpenEdit = (h: PublicHoliday) => {
    setEditingHoliday(h);
    setFormData({
      holiday_name: h.holiday_name,
      holiday_date: h.holiday_date,
      region_code: h.region_code,
      is_active: h.is_active
    });
    setIsModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (editingHoliday) {
        await updateHoliday(editingHoliday.holiday_id, formData);
      } else {
        await createHoliday(formData);
      }
      setIsModalOpen(false);
      fetchHolidays();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to save holiday.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string, name: string) => {
    if (!window.confirm(`Delete public holiday "${name}" (${id})?`)) return;
    try {
      await deleteHoliday(id);
      fetchHolidays();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to delete holiday.');
    }
  };

  const handleCsvImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!csvFile) return;
    setImporting(true);
    try {
      const res = await importHolidaysCSV(csvFile);
      setCsvResult(res);
      fetchHolidays();
    } catch (err: any) {
      alert(err.response?.data?.detail || 'Failed to import CSV.');
    } finally {
      setImporting(false);
    }
  };

  // Calendar Days Computation
  const daysInMonth = new Date(currentYear, currentMonth, 0).getDate();
  const firstDayWeekday = (new Date(currentYear, currentMonth - 1, 1).getDay() + 6) % 7; // Monday=0

  const filteredHolidays = holidays.filter(h => {
    const rMatch = !selectedRegion || h.region_code === selectedRegion;
    const sMatch = !search ||
      h.holiday_name.toLowerCase().includes(search.toLowerCase()) ||
      h.holiday_date.includes(search);
    return rMatch && sMatch;
  });

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-5 rounded-2xl border border-slate-200/80 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#111827] flex items-center gap-2">
            <CalendarDays className="w-5 h-5 text-teal-600" />
            Public Holiday Management
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Dynamic calendar & regional holiday rules loaded from PostgreSQL ({holidays.length} configured)
          </p>
        </div>

        <div className="flex items-center gap-2">
          {/* View Mode Toggle */}
          <div className="flex items-center bg-slate-100 p-1 rounded-xl border border-slate-200 text-xs">
            <button
              onClick={() => setViewMode('calendar')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition ${
                viewMode === 'calendar' ? 'bg-white text-slate-900 shadow-2xs' : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              <CalendarIcon className="w-3.5 h-3.5" />
              Calendar
            </button>
            <button
              onClick={() => setViewMode('table')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition ${
                viewMode === 'table' ? 'bg-white text-slate-900 shadow-2xs' : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              <TableIcon className="w-3.5 h-3.5" />
              Table
            </button>
          </div>

          {canWrite && (
            <>
              <button
                onClick={() => { setCsvFile(null); setCsvResult(null); setIsCsvModalOpen(true); }}
                className="flex items-center gap-1.5 px-3 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold transition"
              >
                <Upload className="w-3.5 h-3.5" />
                CSV Import
              </button>
              <button
                onClick={handleOpenCreate}
                className="flex items-center gap-1.5 px-4 py-2 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-semibold shadow-xs transition"
              >
                <Plus className="w-4 h-4" />
                Add Holiday
              </button>
            </>
          )}
        </div>
      </div>

      {/* Completeness Warning Banner (Clarification 1) */}
      {completeness && !completeness.is_verified && completeness.warning_message && (
        <div className="p-4 bg-amber-50 border border-amber-300 rounded-2xl flex items-start gap-3 shadow-xs">
          <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div className="text-xs">
            <h4 className="font-bold text-amber-900">Holiday Calendar Verification Warning</h4>
            <p className="text-amber-800 mt-0.5 leading-relaxed">{completeness.warning_message}</p>
          </div>
        </div>
      )}

      {/* Filter Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-4 rounded-xl border border-slate-200/80 text-xs shadow-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1 bg-slate-50 border border-slate-200 rounded-lg p-1">
            <button
              onClick={handlePrevMonth}
              className="p-1 hover:bg-slate-200 rounded text-slate-600 transition"
              title="Previous Month"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="font-bold text-slate-900 px-2 min-w-[140px] text-center">
              {monthName} {currentYear}
            </span>
            <button
              onClick={handleNextMonth}
              className="p-1 hover:bg-slate-200 rounded text-slate-600 transition"
              title="Next Month"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          <select
            value={selectedRegion}
            onChange={(e) => setSelectedRegion(e.target.value)}
            className="px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 font-semibold focus:outline-none focus:border-teal-500"
          >
            {regions.map(r => (
              <option key={r} value={r}>Region: {r}</option>
            ))}
          </select>
        </div>

        <div className="relative min-w-[200px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search holiday name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 placeholder-slate-400 focus:outline-none focus:border-teal-500"
          />
        </div>
      </div>

      {/* VIEW: CALENDAR */}
      {viewMode === 'calendar' && (
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-xs">
          {/* Weekday headers */}
          <div className="grid grid-cols-7 gap-2 mb-2 text-center text-[11px] font-bold text-slate-400 uppercase tracking-wider">
            <div>Mon</div>
            <div>Tue</div>
            <div>Wed</div>
            <div>Thu</div>
            <div>Fri</div>
            <div>Sat</div>
            <div>Sun</div>
          </div>

          {/* Days Grid */}
          <div className="grid grid-cols-7 gap-2">
            {/* Blank leading days */}
            {Array.from({ length: firstDayWeekday }).map((_, i) => (
              <div key={`blank-${i}`} className="min-h-[90px] rounded-xl bg-slate-50/50 border border-transparent" />
            ))}

            {/* Actual Month Days */}
            {Array.from({ length: daysInMonth }).map((_, i) => {
              const dayNum = i + 1;
              const dateStr = `${currentYear}-${String(currentMonth).padStart(2, '0')}-${String(dayNum).padStart(2, '0')}`;
              const dayHolidays = holidays.filter(h => h.holiday_date === dateStr && (!selectedRegion || h.region_code === selectedRegion));
              const isToday = new Date().toISOString().split('T')[0] === dateStr;

              return (
                <div
                  key={`day-${dayNum}`}
                  className={`min-h-[90px] p-2 rounded-xl border transition flex flex-col justify-between ${
                    dayHolidays.length > 0
                      ? 'bg-rose-50/40 border-rose-200'
                      : isToday
                      ? 'bg-teal-50/30 border-teal-300'
                      : 'bg-white border-slate-200/70 hover:border-slate-300'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className={`text-xs font-bold ${
                      isToday ? 'w-5 h-5 rounded-full bg-teal-600 text-white flex items-center justify-center text-[10px]' : 'text-slate-700'
                    }`}>
                      {dayNum}
                    </span>
                    {dayHolidays.length > 0 && (
                      <span className="text-[9px] px-1.5 py-0.2 rounded bg-rose-100 text-rose-800 font-bold uppercase">
                        Holiday
                      </span>
                    )}
                  </div>

                  <div className="space-y-1 mt-1">
                    {dayHolidays.map(h => (
                      <div
                        key={h.holiday_id}
                        className="p-1 rounded bg-rose-600 text-white text-[10px] font-semibold truncate shadow-2xs flex items-center justify-between group"
                        title={`${h.holiday_name} (${h.region_code})`}
                      >
                        <span className="truncate">{h.holiday_name}</span>
                        {canWrite && (
                          <button
                            onClick={() => handleOpenEdit(h)}
                            className="opacity-0 group-hover:opacity-100 transition p-0.5 text-white hover:text-amber-200"
                            title="Edit"
                          >
                            <Edit className="w-2.5 h-2.5" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* VIEW: TABLE */}
      {viewMode === 'table' && (
        <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-xs">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-700">
              <thead className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Holiday ID</th>
                  <th className="py-3 px-4">Holiday Name</th>
                  <th className="py-3 px-4">Date</th>
                  <th className="py-3 px-4">Day of Week</th>
                  <th className="py-3 px-4">Region Code</th>
                  <th className="py-3 px-4">Status</th>
                  {canWrite && <th className="py-3 px-4 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {filteredHolidays.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="p-8 text-center text-slate-400">No holidays found.</td>
                  </tr>
                ) : (
                  filteredHolidays.map((h) => {
                    const d = new Date(h.holiday_date);
                    const dayName = d.toLocaleDateString('en-US', { weekday: 'long' });
                    return (
                      <tr key={h.holiday_id} className="hover:bg-slate-50/50 transition">
                        <td className="py-3.5 px-4 font-mono font-bold text-slate-900">{h.holiday_id}</td>
                        <td className="py-3.5 px-4 font-bold text-slate-900">{h.holiday_name}</td>
                        <td className="py-3.5 px-4 font-mono text-slate-600">{h.holiday_date}</td>
                        <td className="py-3.5 px-4 text-slate-500">{dayName}</td>
                        <td className="py-3.5 px-4">
                          <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-mono text-[11px]">
                            {h.region_code}
                          </span>
                        </td>
                        <td className="py-3.5 px-4">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                            h.is_active ? 'bg-teal-50 text-teal-700' : 'bg-slate-100 text-slate-500'
                          }`}>
                            {h.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        {canWrite && (
                          <td className="py-3.5 px-4 text-right">
                            <div className="flex items-center justify-end gap-1.5">
                              <button
                                onClick={() => handleOpenEdit(h)}
                                className="p-1 text-slate-400 hover:text-teal-600 rounded hover:bg-slate-100 transition"
                                title="Edit"
                              >
                                <Edit className="w-3.5 h-3.5" />
                              </button>
                              <button
                                onClick={() => handleDelete(h.holiday_id, h.holiday_name)}
                                className="p-1 text-slate-400 hover:text-rose-600 rounded hover:bg-slate-100 transition"
                                title="Delete"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </td>
                        )}
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Create / Edit Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                {editingHoliday ? `Edit Holiday (${editingHoliday.holiday_id})` : 'Add Public Holiday'}
              </h3>
              <button onClick={() => setIsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Holiday Name</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Independence Day"
                  value={formData.holiday_name}
                  onChange={(e) => setFormData({ ...formData, holiday_name: e.target.value })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Holiday Date</label>
                  <input
                    type="date"
                    required
                    value={formData.holiday_date}
                    onChange={(e) => setFormData({ ...formData, holiday_date: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono"
                  />
                </div>

                <div>
                  <label className="block text-slate-600 font-semibold mb-1">Region Code</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. IN-MH"
                    value={formData.region_code}
                    onChange={(e) => setFormData({ ...formData, region_code: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 font-mono uppercase"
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
                  {submitting ? 'Saving...' : editingHoliday ? 'Update Holiday' : 'Create Holiday'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* CSV Import Modal */}
      {isCsvModalOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 border border-slate-200 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold text-slate-900">Import Public Holidays via CSV</h3>
              <button onClick={() => setIsCsvModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl text-[11px] text-slate-600 space-y-1">
              <p className="font-bold text-slate-800">CSV Column Format Required:</p>
              <code className="block p-1.5 bg-white border border-slate-200 rounded font-mono text-[10px] text-slate-800">
                holiday_name,holiday_date,region_code,is_active<br />
                Diwali,2027-11-08,IN-MH,true
              </code>
            </div>

            {csvResult && (
              <div className="p-3 rounded-xl bg-teal-50 border border-teal-200 text-xs text-teal-800 space-y-1">
                <p className="font-bold">Import Summary:</p>
                <p>Imported: {csvResult.imported_count} | Skipped: {csvResult.skipped_count}</p>
                {csvResult.errors?.length > 0 && (
                  <ul className="text-[10px] text-rose-600 list-disc pl-4 mt-1">
                    {csvResult.errors.slice(0, 3).map((err: string, i: number) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <form onSubmit={handleCsvImport} className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-600 font-semibold mb-1">Select CSV File</label>
                <input
                  type="file"
                  accept=".csv"
                  required
                  onChange={(e) => setCsvFile(e.target.files?.[0] || null)}
                  className="w-full text-xs text-slate-500 file:mr-3 file:py-2 file:px-3 file:rounded-xl file:border-0 file:text-xs file:font-semibold file:bg-teal-50 file:text-teal-700 hover:file:bg-teal-100"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsCsvModalOpen(false)}
                  className="px-4 py-2 border border-slate-200 rounded-xl text-slate-600 hover:bg-slate-50"
                >
                  Close
                </button>
                <button
                  type="submit"
                  disabled={importing || !csvFile}
                  className="px-4 py-2 bg-teal-600 hover:bg-teal-700 text-white rounded-xl font-bold shadow-xs transition disabled:opacity-50"
                >
                  {importing ? 'Importing...' : 'Upload & Parse CSV'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

