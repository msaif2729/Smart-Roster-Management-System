import React, { useState, useRef, useEffect } from 'react';
import { Calendar, ChevronDown, ChevronLeft, ChevronRight, RotateCcw, Check } from 'lucide-react';
import {
  usePlanningPeriod,
  SHORT_MONTH_NAMES,
  MONTH_NAMES,
  getUpcomingMonthPeriod
} from '../../context/PlanningPeriodContext';

export const PlanningPeriodSelector: React.FC = () => {
  const {
    year,
    month,
    formattedPeriod,
    fullFormattedPeriod,
    setPeriod,
    resetToDefault,
    isUpcomingDefault
  } = usePlanningPeriod();

  const [isOpen, setIsOpen] = useState(false);
  const [selectorYear, setSelectorYear] = useState<number>(year);
  const popoverRef = useRef<HTMLDivElement>(null);

  // Sync internal selectorYear when external year changes
  useEffect(() => {
    setSelectorYear(year);
  }, [year]);

  // Click outside to close
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false);
      }
    };

    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
      document.addEventListener('keydown', handleKeyDown);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [isOpen]);

  const handleSelectMonth = (selectedMonth: number) => {
    setPeriod(selectorYear, selectedMonth);
    setIsOpen(false);
  };

  const handlePrevYear = (e: React.MouseEvent) => {
    e.stopPropagation();
    setSelectorYear(prev => prev - 1);
  };

  const handleNextYear = (e: React.MouseEvent) => {
    e.stopPropagation();
    setSelectorYear(prev => prev + 1);
  };

  const handleResetToUpcoming = (e: React.MouseEvent) => {
    e.stopPropagation();
    const upcoming = getUpcomingMonthPeriod();
    setSelectorYear(upcoming.year);
    resetToDefault();
    setIsOpen(false);
  };

  const upcoming = getUpcomingMonthPeriod();

  return (
    <div className="relative inline-block" ref={popoverRef}>
      {/* Trigger Button */}
      <button
        type="button"
        onClick={() => setIsOpen(prev => !prev)}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-label={`Planning Period: ${fullFormattedPeriod}. Click to change target period.`}
        className={`flex items-center space-x-1.5 text-xs px-3 py-1.5 rounded-lg border font-medium transition cursor-pointer select-none ${
          isOpen
            ? 'bg-teal-50 border-teal-300 text-teal-800 shadow-xs'
            : 'bg-slate-100 hover:bg-slate-200/80 border-slate-200 text-slate-700'
        }`}
        title="Change Active Planning & Roster Period"
      >
        <Calendar className={`w-3.5 h-3.5 ${isOpen ? 'text-teal-600' : 'text-slate-500'}`} />
        <span>Target: <strong>{formattedPeriod}</strong></span>
        <ChevronDown className={`w-3 h-3 text-slate-400 transition-transform duration-150 ${isOpen ? 'rotate-180 text-teal-600' : ''}`} />
      </button>

      {/* Popover Dropdown */}
      {isOpen && (
        <div
          role="dialog"
          aria-label="Target Planning Period Picker"
          className="absolute right-0 mt-2 w-72 bg-white rounded-2xl shadow-xl border border-slate-200/90 z-50 p-4 text-xs animate-in fade-in zoom-in-95 duration-100"
        >
          {/* Header */}
          <div className="flex items-center justify-between border-b border-slate-100 pb-3 mb-3">
            <div>
              <div className="font-bold text-slate-900 text-xs">Planning Period</div>
              <div className="text-[11px] text-slate-400 mt-0.5">Shared roster & calendar target</div>
            </div>

            {/* Quick reset to upcoming month */}
            {!isUpcomingDefault && (
              <button
                type="button"
                onClick={handleResetToUpcoming}
                className="flex items-center gap-1 text-[11px] font-semibold text-teal-700 hover:text-teal-800 bg-teal-50 hover:bg-teal-100 px-2 py-1 rounded-md transition"
                title="Reset to upcoming month"
              >
                <RotateCcw className="w-3 h-3" />
                <span>Upcoming</span>
              </button>
            )}
          </div>

          {/* Year Navigation Bar */}
          <div className="flex items-center justify-between bg-slate-50 border border-slate-200/70 rounded-xl p-1 mb-3">
            <button
              type="button"
              onClick={handlePrevYear}
              className="p-1 hover:bg-white rounded-lg text-slate-600 transition shadow-2xs hover:text-slate-900"
              title="Previous Year"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="font-bold text-slate-900 text-xs font-mono">
              {selectorYear}
            </span>
            <button
              type="button"
              onClick={handleNextYear}
              className="p-1 hover:bg-white rounded-lg text-slate-600 transition shadow-2xs hover:text-slate-900"
              title="Next Year"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          {/* Month Grid (12 months) */}
          <div className="grid grid-cols-3 gap-1.5 mb-3">
            {SHORT_MONTH_NAMES.map((mName, idx) => {
              const mNum = idx + 1;
              const isSelected = selectorYear === year && mNum === month;
              const isUpcoming = selectorYear === upcoming.year && mNum === upcoming.month;

              return (
                <button
                  key={mName}
                  type="button"
                  onClick={() => handleSelectMonth(mNum)}
                  className={`py-2 px-1 rounded-xl text-center text-xs font-semibold transition relative cursor-pointer ${
                    isSelected
                      ? 'bg-teal-600 text-white shadow-xs'
                      : isUpcoming
                      ? 'bg-teal-50 text-teal-900 hover:bg-teal-100 border border-teal-200 font-bold'
                      : 'bg-slate-50/70 hover:bg-slate-100 text-slate-700'
                  }`}
                  title={`${MONTH_NAMES[idx]} ${selectorYear}${isUpcoming ? ' (Default Upcoming Month)' : ''}`}
                >
                  <span>{mName}</span>
                  {isSelected && (
                    <span className="absolute top-1 right-1">
                      <Check className="w-2.5 h-2.5 text-white" />
                    </span>
                  )}
                  {isUpcoming && !isSelected && (
                    <span
                      className="absolute top-1 right-1 w-1.5 h-1.5 rounded-full bg-teal-500"
                      title="Upcoming Month"
                    />
                  )}
                </button>
              );
            })}
          </div>

          {/* Footer Period Summary */}
          <div className="pt-2.5 border-t border-slate-100 flex items-center justify-between text-[11px] text-slate-400">
            <span>Active: <strong className="text-slate-700 font-mono">{formattedPeriod}</strong></span>
            <button
              type="button"
              onClick={() => setIsOpen(false)}
              className="font-medium text-slate-500 hover:text-slate-800 transition"
            >
              Done
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

