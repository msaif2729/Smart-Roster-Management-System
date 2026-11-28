import React, { createContext, useContext, useState, useEffect, useMemo } from 'react';

export interface PlanningPeriod {
  year: number;
  month: number; // 1 to 12
}

export interface PlanningPeriodContextType {
  year: number;
  month: number; // 1 to 12
  monthName: string; // e.g. "December"
  shortMonthName: string; // e.g. "Dec"
  formattedPeriod: string; // e.g. "Dec 2026"
  fullFormattedPeriod: string; // e.g. "December 2026"
  periodStartDate: string; // e.g. "2026-12-01"
  periodEndDate: string; // e.g. "2026-12-31"
  daysInMonth: number; // e.g. 31
  setPeriod: (year: number, month: number) => void;
  nextMonth: () => void;
  prevMonth: () => void;
  resetToDefault: () => void;
  isUpcomingDefault: boolean;
}

const STORAGE_KEY = 'datastraw_planning_period';

export const MONTH_NAMES = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December'
];

export const SHORT_MONTH_NAMES = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'
];

/**
 * Option A: Upcoming Calendar Month calculation.
 * Example:
 * - If current date is November 2026, upcoming month is December 2026.
 * - If current date is December 2026, upcoming month is January 2027 (year rolls over).
 */
export const getUpcomingMonthPeriod = (referenceDate: Date = new Date()): PlanningPeriod => {
  const currentYear = referenceDate.getFullYear();
  const currentMonth = referenceDate.getMonth() + 1; // 1-12

  if (currentMonth === 12) {
    return { year: currentYear + 1, month: 1 };
  } else {
    return { year: currentYear, month: currentMonth + 1 };
  }
};

/**
 * Validates and restores period from localStorage, or falls back to Option A (upcoming month).
 * Safely handles missing, invalid JSON, or out-of-range values.
 */
export const getInitialPeriod = (): PlanningPeriod => {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (
        parsed &&
        typeof parsed.year === 'number' &&
        typeof parsed.month === 'number' &&
        parsed.year >= 2000 &&
        parsed.year <= 2100 &&
        parsed.month >= 1 &&
        parsed.month <= 12
      ) {
        return { year: parsed.year, month: parsed.month };
      }
    }
  } catch (err) {
    console.warn('[PlanningPeriodContext] Corrupted or invalid localStorage state, falling back to default:', err);
  }
  return getUpcomingMonthPeriod();
};

const PlanningPeriodContext = createContext<PlanningPeriodContextType | undefined>(undefined);

export const PlanningPeriodProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [period, setPeriodState] = useState<PlanningPeriod>(getInitialPeriod);

  // Sync state changes to localStorage
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(period));
    } catch (err) {
      console.warn('[PlanningPeriodContext] Failed to persist period to localStorage:', err);
    }
  }, [period]);

  const setPeriod = (year: number, month: number) => {
    let targetYear = year;
    let targetMonth = month;
    while (targetMonth > 12) {
      targetMonth -= 12;
      targetYear += 1;
    }
    while (targetMonth < 1) {
      targetMonth += 12;
      targetYear -= 1;
    }
    setPeriodState({ year: targetYear, month: targetMonth });
  };

  const nextMonth = () => {
    setPeriodState(prev => {
      if (prev.month === 12) {
        return { year: prev.year + 1, month: 1 };
      }
      return { year: prev.year, month: prev.month + 1 };
    });
  };

  const prevMonth = () => {
    setPeriodState(prev => {
      if (prev.month === 1) {
        return { year: prev.year - 1, month: 12 };
      }
      return { year: prev.year, month: prev.month - 1 };
    });
  };

  const resetToDefault = () => {
    const def = getUpcomingMonthPeriod();
    setPeriodState(def);
  };

  const contextValue = useMemo<PlanningPeriodContextType>(() => {
    const { year, month } = period;
    const monthIndex = month - 1;
    const monthName = MONTH_NAMES[monthIndex];
    const shortMonthName = SHORT_MONTH_NAMES[monthIndex];
    const formattedPeriod = `${shortMonthName} ${year}`;
    const fullFormattedPeriod = `${monthName} ${year}`;

    // ISO dates
    const paddedMonth = String(month).padStart(2, '0');
    const periodStartDate = `${year}-${paddedMonth}-01`;
    const daysInMonth = new Date(year, month, 0).getDate();
    const periodEndDate = `${year}-${paddedMonth}-${String(daysInMonth).padStart(2, '0')}`;

    const defaultPeriod = getUpcomingMonthPeriod();
    const isUpcomingDefault = year === defaultPeriod.year && month === defaultPeriod.month;

    return {
      year,
      month,
      monthName,
      shortMonthName,
      formattedPeriod,
      fullFormattedPeriod,
      periodStartDate,
      periodEndDate,
      daysInMonth,
      setPeriod,
      nextMonth,
      prevMonth,
      resetToDefault,
      isUpcomingDefault,
    };
  }, [period]);

  return (
    <PlanningPeriodContext.Provider value={contextValue}>
      {children}
    </PlanningPeriodContext.Provider>
  );
};

export const usePlanningPeriod = (): PlanningPeriodContextType => {
  const context = useContext(PlanningPeriodContext);
  if (!context) {
    throw new Error('usePlanningPeriod must be used within a PlanningPeriodProvider');
  }
  return context;
};

