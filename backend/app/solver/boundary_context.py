"""Published Prior-Month H6/H7 Boundary Context Hydration & Serialization.

Automatically retrieves authoritative prior-month weekly-off carry-forward and
boundary-week execution history from the latest ``PUBLISHED`` previous-month
``RosterRun`` without fabricating missing data, while preserving any explicit
``PriorMonthEmployeeContext`` supplied by the caller.
"""

from datetime import date, timedelta
import json
from typing import Any, Dict, List, Optional, Set, Tuple
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.roster import RosterAssignment, RosterDaySchedule, RosterRun
from app.models.scheduling import EmployeeCapacity, Shift, WeeklyOffPolicy
from app.solver.data_loader import calculate_shift_durations, select_latest_published_run
from app.solver.model_builder import (
    PendingReplacementOffObligation,
    PriorMonthEmployeeContext,
)


def _safe_load_notes(notes_raw: Optional[str]) -> Dict[str, Any]:
    if not notes_raw:
        return {}
    try:
        parsed = json.loads(notes_raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def serialize_prior_month_context(
    prior_context: Optional[Dict[str, PriorMonthEmployeeContext]],
) -> Dict[str, Dict[str, Any]]:
    """Serialize non-obligation fields of PriorMonthEmployeeContext for notes JSON."""
    if not prior_context:
        return {}
    serialized: Dict[str, Dict[str, Any]] = {}
    for emp_id, ctx in sorted(prior_context.items()):
        serialized[emp_id] = {
            "employee_id": ctx.employee_id,
            "carry_forward_sevenths": int(ctx.carry_forward_sevenths),
            "boundary_week_prior_days": int(ctx.boundary_week_prior_days),
            "boundary_week_prior_accrual_sevenths": int(ctx.boundary_week_prior_accrual_sevenths),
            "boundary_week_actual_offs": int(ctx.boundary_week_actual_offs),
            "boundary_week_actual_work_minutes": int(ctx.boundary_week_actual_work_minutes),
            "boundary_week_prior_weekly_cap_minutes": (
                int(ctx.boundary_week_prior_weekly_cap_minutes)
                if ctx.boundary_week_prior_weekly_cap_minutes is not None
                else None
            ),
            "has_published_history": bool(ctx.has_published_history),
        }
    return serialized


def deserialize_prior_month_context_from_notes(
    notes: Dict[str, Any],
    carried_by_emp: Optional[Dict[str, List[PendingReplacementOffObligation]]] = None,
) -> Dict[str, PriorMonthEmployeeContext]:
    """Reconstruct PriorMonthEmployeeContext from persisted run notes + carried obligations."""
    carried = carried_by_emp or {}
    prior_ctx: Dict[str, PriorMonthEmployeeContext] = {}

    raw_prior = notes.get("prior_month_context")
    raw_ledgers = notes.get("weekly_off_ledgers")

    emp_ids: Set[str] = set(carried.keys())
    if isinstance(raw_prior, dict):
        emp_ids.update(str(k) for k in raw_prior.keys())
    if isinstance(raw_ledgers, dict):
        for emp_id, l_dict in raw_ledgers.items():
            if isinstance(l_dict, dict) and int(l_dict.get("prior_carry_forward_sevenths", 0) or 0) != 0:
                emp_ids.add(str(emp_id))

    for emp_id in sorted(emp_ids):
        p_dict = raw_prior.get(emp_id) if isinstance(raw_prior, dict) else None
        l_dict = raw_ledgers.get(emp_id) if isinstance(raw_ledgers, dict) else None
        if isinstance(p_dict, dict):
            prior_cap_raw = p_dict.get("boundary_week_prior_weekly_cap_minutes")
            prior_ctx[emp_id] = PriorMonthEmployeeContext(
                employee_id=emp_id,
                carry_forward_sevenths=int(p_dict.get("carry_forward_sevenths", 0) or 0),
                boundary_week_prior_days=int(p_dict.get("boundary_week_prior_days", 0) or 0),
                boundary_week_prior_accrual_sevenths=int(
                    p_dict.get("boundary_week_prior_accrual_sevenths", 0) or 0
                ),
                boundary_week_actual_offs=int(p_dict.get("boundary_week_actual_offs", 0) or 0),
                boundary_week_actual_work_minutes=int(p_dict.get("boundary_week_actual_work_minutes", 0) or 0),
                boundary_week_prior_weekly_cap_minutes=(
                    int(prior_cap_raw) if prior_cap_raw is not None else None
                ),
                has_published_history=bool(p_dict.get("has_published_history", False)),
                carried_pending_replacement_offs=list(carried.get(emp_id, [])),
            )
        else:
            cf_val = (
                int(l_dict.get("prior_carry_forward_sevenths", 0) or 0)
                if isinstance(l_dict, dict)
                else 0
            )
            prior_ctx[emp_id] = PriorMonthEmployeeContext(
                employee_id=emp_id,
                carry_forward_sevenths=cf_val,
                carried_pending_replacement_offs=list(carried.get(emp_id, [])),
            )

    return prior_ctx


def load_published_prior_month_context(
    db: Session,
    *,
    year: int,
    month: int,
    region_code: str,
    active_employee_ids: Set[str],
    explicit_prior_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
) -> Optional[Dict[str, PriorMonthEmployeeContext]]:
    """Auto-load prior-month H6/H7 boundary context from PUBLISHED Month M-1 when none supplied.

    - If ``explicit_prior_context`` is not None, preserves caller context untouched.
    - Otherwise queries the latest ``PUBLISHED`` ``RosterRun`` for Month ``M-1`` and
      matching ``region_code`` without fabricating missing historical records.
    - Only employees present in the published Month ``M-1`` run receive
      ``has_published_history=True``; newly hired employees start cleanly without
      fabricated prior-month shifts or offs.
    """
    if explicit_prior_context is not None:
        return explicit_prior_context

    if not active_employee_ids:
        return None

    period_start = date(year, month, 1)
    prev_month_end = period_start - timedelta(days=1)
    prev_month_start = date(prev_month_end.year, prev_month_end.month, 1)

    prev_run = select_latest_published_run(
        session=db,
        roster_month=prev_month_start,
        region_code=region_code,
    )
    if prev_run is None:
        return None

    prev_notes = _safe_load_notes(prev_run.notes)
    raw_ledgers = prev_notes.get("weekly_off_ledgers")
    if not isinstance(raw_ledgers, dict):
        raw_ledgers = {}

    prior_cfg = prev_notes.get("model_config")
    prior_counts_full_shift = (
        bool(prior_cfg.get("capacity_counts_full_shift_hours", True))
        if isinstance(prior_cfg, dict)
        else True
    )

    prev_emp_ids: Set[str] = set(
        db.scalars(
            select(RosterDaySchedule.employee_id)
            .filter(RosterDaySchedule.roster_run_id == prev_run.roster_run_id)
            .distinct()
        ).all()
    ) | {str(k) for k in raw_ledgers.keys()}

    if not prev_emp_ids:
        return None

    # Identify prior-month dates falling inside Month M's opening ISO week (Monday..Sunday)
    prior_days_needed = period_start.weekday()  # 0=Mon (no prior days) .. 6=Sun (Mon..Sat prior)
    prior_dates: List[date] = [
        period_start - timedelta(days=offset)
        for offset in range(prior_days_needed, 0, -1)
    ]

    sched_by_emp_date: Dict[Tuple[str, date], RosterDaySchedule] = {}
    shift_net_mins_map: Dict[str, int] = {}
    asg_mins_by_emp_date: Dict[Tuple[str, date], int] = {}
    policies_by_emp: Dict[str, List[WeeklyOffPolicy]] = {}
    capacities_by_emp: Dict[str, List[EmployeeCapacity]] = {}

    if prior_dates:
        prior_start, prior_end = prior_dates[0], prior_dates[-1]

        for row in db.scalars(
            select(RosterDaySchedule).filter(
                RosterDaySchedule.roster_run_id == prev_run.roster_run_id,
                RosterDaySchedule.work_date >= prior_start,
                RosterDaySchedule.work_date <= prior_end,
            )
        ).all():
            sched_by_emp_date[(row.employee_id, row.work_date)] = row

        for sh in db.scalars(select(Shift)).all():
            _, net_m, _ = calculate_shift_durations(sh.start_time, sh.end_time, sh.break_minutes)
            shift_net_mins_map[sh.shift_id] = net_m

        if not prior_counts_full_shift:
            for asg in db.scalars(
                select(RosterAssignment).filter(
                    RosterAssignment.roster_run_id == prev_run.roster_run_id,
                    RosterAssignment.work_date >= prior_start,
                    RosterAssignment.work_date <= prior_end,
                    RosterAssignment.assignment_status == "WORK",
                )
            ).all():
                key = (asg.employee_id, asg.work_date)
                asg_mins_by_emp_date[key] = (
                    asg_mins_by_emp_date.get(key, 0)
                    + int(round(float(asg.assigned_hours or 0) * 60))
                )

        for pol in db.scalars(
            select(WeeklyOffPolicy)
            .filter(
                WeeklyOffPolicy.is_active == True,
                WeeklyOffPolicy.effective_from <= prior_end,
                or_(WeeklyOffPolicy.effective_to.is_(None), WeeklyOffPolicy.effective_to >= prior_start),
            )
            .order_by(WeeklyOffPolicy.effective_from, WeeklyOffPolicy.weekly_off_policy_id)
        ).all():
            if pol.employee_id in active_employee_ids:
                policies_by_emp.setdefault(pol.employee_id, []).append(pol)

        for cap in db.scalars(
            select(EmployeeCapacity)
            .filter(
                EmployeeCapacity.effective_from <= prior_end,
                or_(EmployeeCapacity.effective_to.is_(None), EmployeeCapacity.effective_to >= prior_start),
            )
            .order_by(EmployeeCapacity.effective_from, EmployeeCapacity.capacity_id)
        ).all():
            if cap.employee_id in active_employee_ids:
                capacities_by_emp.setdefault(cap.employee_id, []).append(cap)

    hydrated: Dict[str, PriorMonthEmployeeContext] = {}
    for emp_id in sorted(active_employee_ids):
        if emp_id not in prev_emp_ids:
            continue

        # 1. Extract normal fractional carry-forward (separated from pending replacement offs)
        l_dict = raw_ledgers.get(emp_id)
        carry_cf_7 = 0
        if isinstance(l_dict, dict):
            if l_dict.get("post_replacement_fractional_balance_sevenths") is not None:
                carry_cf_7 = int(l_dict["post_replacement_fractional_balance_sevenths"])
            elif l_dict.get("ending_fractional_balance_sevenths") is not None:
                pending_cnt = int(l_dict.get("pending_replacement_offs_count", 0) or 0)
                carry_cf_7 = int(l_dict["ending_fractional_balance_sevenths"]) - 7 * pending_cnt

        # 2. Compute boundary-week prior metrics only over actual published schedules
        if not prior_dates:
            hydrated[emp_id] = PriorMonthEmployeeContext(
                employee_id=emp_id,
                carry_forward_sevenths=carry_cf_7,
                boundary_week_prior_days=0,
                boundary_week_prior_accrual_sevenths=0,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=0,
                boundary_week_prior_weekly_cap_minutes=None,
                has_published_history=True,
            )
            continue

        emp_scheds: List[RosterDaySchedule] = []
        covered_dates: List[date] = []
        for d in prior_dates:
            ds = sched_by_emp_date.get((emp_id, d))
            if ds is not None:
                emp_scheds.append(ds)
                covered_dates.append(d)

        actual_offs = sum(1 for ds in emp_scheds if ds.status == "WEEKLY_OFF")
        actual_work_mins = 0
        for ds in emp_scheds:
            if ds.status == "WORK":
                if prior_counts_full_shift and ds.shift_id and ds.shift_id in shift_net_mins_map:
                    actual_work_mins += shift_net_mins_map[ds.shift_id]
                elif not prior_counts_full_shift:
                    actual_work_mins += asg_mins_by_emp_date.get(
                        (emp_id, ds.work_date),
                        int(round(float(ds.assigned_hours or 0) * 60)),
                    )
                else:
                    actual_work_mins += int(round(float(ds.assigned_hours or 0) * 60))

        emp_pols = policies_by_emp.get(emp_id, [])
        prior_accrual_7 = 0
        for d in covered_dates:
            pol_matches = [
                p for p in emp_pols
                if p.effective_from <= d and (p.effective_to is None or p.effective_to >= d)
            ]
            if len(pol_matches) == 1:
                prior_accrual_7 += int(pol_matches[0].offs_per_week)

        # Resolve prior weekly cap ONLY if all prior boundary days are covered unambiguously
        prior_weekly_cap_mins: Optional[int] = None
        if len(covered_dates) == len(prior_dates) and covered_dates:
            emp_caps = capacities_by_emp.get(emp_id, [])
            daily_caps: List[int] = []
            for d in covered_dates:
                cap_matches = [
                    c for c in emp_caps
                    if (c.effective_from is None or c.effective_from <= d)
                    and (c.effective_to is None or c.effective_to >= d)
                ]
                if len(cap_matches) != 1:
                    daily_caps = []
                    break
                daily_caps.append(int(round(float(cap_matches[0].max_hours_per_week) * 60)))
            if len(daily_caps) == len(covered_dates):
                prior_weekly_cap_mins = int(round(sum(daily_caps) / float(len(daily_caps))))

        hydrated[emp_id] = PriorMonthEmployeeContext(
            employee_id=emp_id,
            carry_forward_sevenths=carry_cf_7,
            boundary_week_prior_days=len(covered_dates),
            boundary_week_prior_accrual_sevenths=prior_accrual_7,
            boundary_week_actual_offs=actual_offs,
            boundary_week_actual_work_minutes=actual_work_mins,
            boundary_week_prior_weekly_cap_minutes=prior_weekly_cap_mins,
            has_published_history=True,
        )

    return hydrated if hydrated else None
