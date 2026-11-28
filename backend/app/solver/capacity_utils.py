"""Shared Pure Capacity Calculation Utilities for Module 3 (H5/H6).

Placed in a neutral module with zero dependencies on ``model_builder``,
``pre_solver_validator``, or ``independent_validator`` so all three components
enforce identical H6 ISO-week and partial-week capacity rules without circular
imports.
"""

from datetime import date
from typing import Callable, Dict, List, Optional, Tuple


def group_dates_by_iso_week(dates: List[date]) -> List[Tuple[int, int, List[date]]]:
    """Partition ordered dates into Monday-Sunday calendar ISO weeks."""
    weeks: Dict[Tuple[int, int], List[date]] = {}
    order: List[Tuple[int, int]] = []
    for d in sorted(dates):
        iso_year, iso_week, _ = d.isocalendar()
        key = (iso_year, iso_week)
        if key not in weeks:
            weeks[key] = []
            order.append(key)
        weeks[key].append(d)
    return [(yr, wk, weeks[(yr, wk)]) for yr, wk in order]


def compute_weekly_capacity_limit_minutes(
    week_dates: List[date],
    *,
    is_first_week: bool,
    has_published_history: bool,
    boundary_week_prior_days: int,
    boundary_week_prior_weekly_cap_minutes: Optional[int],
    resolve_daily_weekly_cap_minutes: Callable[[date], Optional[int]],
) -> Tuple[int, bool]:
    """Compute the H6 ISO-week capacity limit in integer minutes.

    Returns ``(weekly_cap_minutes, uses_verified_boundary_history)``:
    - Verified cross-month boundary week (first week with published history,
      ``boundary_week_prior_days > 0``, and ``boundary_week_prior_weekly_cap_minutes``):
      combines prior-day weighted weekly capacity + current-month daily weekly capacities
      over the combined week length (7 days for standard Month M-1 -> Month M splits).
    - Complete 7-day calendar week inside the month (``len(week_dates) == 7``):
      computes ``int(round(sum_d(cap_weekly_min(d)) / 7.0))``, preserving exact
      mid-week effective-dated capacity proration.
    - Isolated partial calendar week (``1 <= len(week_dates) < 7`` without verified
      boundary history): evaluates the applicable contractual weekly limit averaged
      across the covered days in the partial window (``round(sum / covered_days)``),
      preventing sub-shift ``k/7`` over-proration (such as ``411m < 420m`` on 1-day
      weeks) under full net shift-hour accounting while strictly enforcing H5 daily
      bounds and never exceeding the employee's actual weekly capacity.
    """
    if not week_dates:
        return 0, False

    current_week_cap_sum = 0
    covered_days = 0
    for d in week_dates:
        cap_mins = resolve_daily_weekly_cap_minutes(d)
        if cap_mins is not None:
            current_week_cap_sum += int(cap_mins)
            covered_days += 1

    if (
        is_first_week
        and has_published_history
        and boundary_week_prior_days > 0
        and boundary_week_prior_weekly_cap_minutes is not None
    ):
        total_days = boundary_week_prior_days + len(week_dates)
        full_week_cap_mins = int(
            round(
                (boundary_week_prior_days * int(boundary_week_prior_weekly_cap_minutes) + current_week_cap_sum)
                / float(max(7, total_days))
            )
        )
        return full_week_cap_mins, True

    if len(week_dates) == 7:
        return int(round(current_week_cap_sum / 7.0)), False

    if covered_days == 0:
        return 0, False

    return int(round(current_week_cap_sum / float(covered_days))), False
