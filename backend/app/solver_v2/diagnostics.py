"""Deterministic Infeasibility & Shortfall Diagnostics for V2 Solver (Step 2).

Pure deterministic input analysis used when STRICT CP-SAT returns INFEASIBLE
(without invoking a second CP-SAT optimization solve):
- Identifies operating (date, brand_id, process_id) slots where qualified and
  actively assigned available staff < minimum_staff.
- Explains exact blockers per assigned employee (approved leave, comp-off,
  unavailability, fixed weekly off, missing qualification, daily capacity).
- Surfaces advisory qualified peers clearly marked as NOT immediately assignable
  without an active assignment or manager override.
- Identifies single-employee daily capacity / multi-brand overload bottlenecks
  and ISO-week staffing deficits.
- Provides a clear coupled-constraint summary if infeasibility stems from
  cross-day shift rest or multi-brand coupling rather than a single-day deficit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.solver.capacity_utils import group_dates_by_iso_week
from app.solver_v2.data_loader import V2SchedulingInputData


@dataclass
class DeterministicConflict:
    """Human-readable conflict or shortfall explanation produced deterministically."""

    code: str
    severity: str  # 'ERROR', 'WARNING', 'INFO'
    category: str
    message: str
    conflict_date: Optional[date] = None
    brand_id: Optional[str] = None
    process_id: Optional[str] = None
    employee_id: Optional[str] = None
    required_value: Optional[float] = None
    actual_value: Optional[float] = None
    details: Dict[str, Any] = field(default_factory=dict)


def _get_effective_brand_cap(
    allow_multi_brand_per_shift: bool,
    max_brands_per_employee_per_day: Optional[int],
) -> Optional[int]:
    if not allow_multi_brand_per_shift:
        if max_brands_per_employee_per_day is not None:
            return min(1, max_brands_per_employee_per_day)
        return 1
    return max_brands_per_employee_per_day


def _find_advisory_qualified_peers(
    data: V2SchedulingInputData,
    d: date,
    brand_id: str,
    process_id: str,
    req_minutes: int,
    min_shift_net: int,
    already_assigned_eids: Set[str],
) -> List[Dict[str, Any]]:
    """Return qualified peers lacking an active assignment for advisory display only."""
    advisory: List[Dict[str, Any]] = []
    for emp_id in sorted(data.employees.keys()):
        if emp_id in already_assigned_eids:
            continue
        if not data.is_qualified(emp_id, process_id):
            continue
        if data.get_absence(emp_id, d) is not None:
            continue
        pol = data.get_weekly_off_policy(emp_id, d)
        if pol is not None and pol.policy_type == "FIXED" and d.weekday() in pol.fixed_weekdays:
            continue
        cap = data.get_capacity(emp_id, d)
        if cap is None:
            continue
        cap_daily_mins = int(round(cap.max_hours_per_day * 60))
        if cap_daily_mins < max(min_shift_net, req_minutes):
            continue
        # Estimate already committed minimum workload on same day across assigned open processes
        committed_mins = 0
        for obp_b, obp_p in data.daily_eligibility.get((emp_id, d), set()):
            if data.is_operating(obp_b, obp_p, d):
                ohrs = data.daily_coverage[(obp_b, obp_p, d)][2]
                committed_mins += int(round(ohrs * 60))
        spare_mins = max(0, cap_daily_mins - committed_mins)
        advisory.append(
            {
                "employee_id": emp_id,
                "pod_id": data.employees[emp_id].pod_id,
                "estimated_spare_hours": round(spare_mins / 60.0, 2),
                "has_active_assignment": False,
                "requires_assignment_or_override": True,
                "note": (
                    f"{emp_id} is qualified in {process_id} but has no active assignment to "
                    f"({brand_id}, {process_id}); requires assignment or manual override."
                ),
            }
        )
    return advisory[:5]


def analyze_infeasibility_deterministically(
    data: V2SchedulingInputData,
    *,
    allow_multi_brand_per_shift: bool = True,
    max_brands_per_employee_per_day: Optional[int] = None,
) -> List[DeterministicConflict]:
    """Deterministically explain likely causes when STRICT CP-SAT returns INFEASIBLE."""
    conflicts: List[DeterministicConflict] = []
    min_shift_net = min((s.net_work_minutes for s in data.shifts.values()), default=0)
    max_shift_net = max((s.net_work_minutes for s in data.shifts.values()), default=0)
    brand_cap = _get_effective_brand_cap(allow_multi_brand_per_shift, max_brands_per_employee_per_day)

    # Index ALL active assignments (even unqualified ones excluded from daily_eligibility)
    assigned_on_date: Dict[Tuple[date, str, str], Set[str]] = {}
    for asg in list(data.assignments) + list(data.unqualified_assignments):
        if not asg.is_active:
            continue
        for d in data.dates:
            if asg.valid_from <= d and (asg.valid_to is None or asg.valid_to >= d):
                assigned_on_date.setdefault((d, asg.brand_id, asg.process_id), set()).add(asg.employee_id)

    # 1. Daily supply vs minimum_staff per operating (d, brand_id, process_id)
    tight_slots: List[Tuple[date, str, str, int, int]] = []
    for d in data.dates:
        for bid, pid in sorted(data.operating_processes.get(d, set())):
            min_staff, _max_staff, req_hours = data.daily_coverage[(bid, pid, d)]
            if min_staff <= 0:
                continue
            req_mins = int(round(req_hours * 60))
            assigned_eids = assigned_on_date.get((d, bid, pid), set())
            eligible_avail: List[str] = []
            blockers: List[str] = []

            for emp_id in sorted(assigned_eids):
                if not data.is_qualified(emp_id, pid):
                    blockers.append(f"{emp_id}: UNQUALIFIED_FOR_{pid}")
                    continue
                absence = data.get_absence(emp_id, d)
                if absence is not None:
                    blockers.append(f"{emp_id}: {absence.absence_type} ({absence.source_id})")
                    continue
                pol = data.get_weekly_off_policy(emp_id, d)
                if pol is not None and pol.policy_type == "FIXED" and d.weekday() in pol.fixed_weekdays:
                    blockers.append(f"{emp_id}: FIXED_WEEKLY_OFF")
                    continue
                cap = data.get_capacity(emp_id, d)
                if cap is None:
                    blockers.append(f"{emp_id}: NO_CAPACITY")
                    continue
                cap_mins = int(round(cap.max_hours_per_day * 60))
                if cap_mins < min_shift_net or max_shift_net < req_mins or cap_mins < req_mins:
                    blockers.append(f"{emp_id}: INSUFFICIENT_DAILY_CAPACITY")
                    continue
                eligible_avail.append(emp_id)

            if len(eligible_avail) < min_staff:
                advisory = _find_advisory_qualified_peers(
                    data, d, bid, pid, req_mins, min_shift_net, assigned_eids
                )
                blocker_text = "; ".join(blockers) if blockers else "no active assigned & qualified staff"
                conflicts.append(
                    DeterministicConflict(
                        code="INSUFFICIENT_DAILY_ELIGIBLE_STAFF",
                        severity="ERROR",
                        category="COVERAGE",
                        message=(
                            f"Coverage shortfall on {d} for ({bid}, {pid}): requires minimum_staff={min_staff}, "
                            f"available qualified/eligible={len(eligible_avail)} ({blocker_text})."
                        ),
                        conflict_date=d,
                        brand_id=bid,
                        process_id=pid,
                        required_value=float(min_staff),
                        actual_value=float(len(eligible_avail)),
                        details={
                            "available_employees": eligible_avail,
                            "blockers": blockers,
                            "advisory_unassigned_qualified_peers": advisory,
                        },
                    )
                )
            elif len(eligible_avail) == min_staff:
                tight_slots.append((d, bid, pid, min_staff, len(eligible_avail)))

    # 2. Mandatory sole-provider daily workload / brand-cap overload checks
    # If an employee is the ONLY available eligible resource on date d for multiple open processes,
    # their combined workload must fit in a single shift & daily capacity (and brand_cap if set).
    sole_obligations: Dict[Tuple[str, date], List[Tuple[str, str, int]]] = {}
    for d in data.dates:
        for bid, pid in sorted(data.operating_processes.get(d, set())):
            min_staff, _max_staff, req_hours = data.daily_coverage[(bid, pid, d)]
            if min_staff <= 0:
                continue
            avail = [
                emp_id
                for emp_id in sorted(data.employees.keys())
                if (bid, pid) in data.daily_eligibility.get((emp_id, d), set())
                and data.get_absence(emp_id, d) is None
                and not (
                    data.get_weekly_off_policy(emp_id, d) is not None
                    and data.get_weekly_off_policy(emp_id, d).policy_type == "FIXED"
                    and d.weekday() in data.get_weekly_off_policy(emp_id, d).fixed_weekdays
                )
            ]
            if len(avail) == min_staff and min_staff > 0:
                req_mins = int(round(req_hours * 60))
                for emp_id in avail:
                    sole_obligations.setdefault((emp_id, d), []).append((bid, pid, req_mins))

    for (emp_id, d), items in sorted(sole_obligations.items()):
        total_req_mins = sum(item[2] for item in items)
        distinct_brands = sorted({item[0] for item in items})
        cap = data.get_capacity(emp_id, d)
        cap_daily_mins = int(round(cap.max_hours_per_day * 60)) if cap is not None else 0
        if total_req_mins > min(max_shift_net, cap_daily_mins):
            conflicts.append(
                DeterministicConflict(
                    code="SOLE_PROVIDER_DAILY_CAPACITY_EXCEEDED",
                    severity="ERROR",
                    category="CAPACITY",
                    message=(
                        f"Employee {emp_id} is required across {len(items)} process(es) on {d} "
                        f"totaling {total_req_mins / 60:.2f}h, exceeding shift/daily limit "
                        f"({min(max_shift_net, cap_daily_mins) / 60:.2f}h)."
                    ),
                    conflict_date=d,
                    employee_id=emp_id,
                    required_value=round(total_req_mins / 60.0, 2),
                    actual_value=round(min(max_shift_net, cap_daily_mins) / 60.0, 2),
                    details={"mandatory_processes": [(b, p) for b, p, _ in items]},
                )
            )
        if brand_cap is not None and len(distinct_brands) > brand_cap:
            conflicts.append(
                DeterministicConflict(
                    code="SOLE_PROVIDER_BRAND_CAP_EXCEEDED",
                    severity="ERROR",
                    category="BRAND_LIMIT",
                    message=(
                        f"Employee {emp_id} is required for {len(distinct_brands)} brands {distinct_brands} on {d}, "
                        f"exceeding configured brand limit {brand_cap}."
                    ),
                    conflict_date=d,
                    employee_id=emp_id,
                    required_value=float(len(distinct_brands)),
                    actual_value=float(brand_cap),
                    details={"brands": distinct_brands},
                )
            )

    # 3. ISO-week pool capacity checks for processes vs FLEXIBLE/FIXED weekly offs
    weeks = group_dates_by_iso_week(data.dates)
    for iso_year, iso_week, wdates in weeks:
        if len(wdates) < 7:
            continue
        # Check each (brand, process) operating in this week: total demand vs total non-off employee-days
        bp_days: Dict[Tuple[str, str], int] = {}
        for d in wdates:
            for bid, pid in data.operating_processes.get(d, set()):
                min_s = data.daily_coverage[(bid, pid, d)][0]
                if min_s > 0:
                    bp_days[(bid, pid)] = bp_days.get((bid, pid), 0) + min_s

        for (bid, pid), required_emp_days in sorted(bp_days.items()):
            candidate_eids = sorted(
                {
                    emp_id
                    for emp_id in data.employees
                    if any((bid, pid) in data.daily_eligibility.get((emp_id, d), set()) for d in wdates)
                }
            )
            max_supply_emp_days = 0
            for emp_id in candidate_eids:
                non_absent_eligible_days = 0
                guaranteed_offs = 0
                flex_offs_min = 0
                for d in wdates:
                    pol = data.get_weekly_off_policy(emp_id, d)
                    if data.get_absence(emp_id, d) is not None:
                        continue
                    if pol is not None and pol.policy_type == "FIXED" and d.weekday() in pol.fixed_weekdays:
                        guaranteed_offs += 1
                        continue
                    if (bid, pid) in data.daily_eligibility.get((emp_id, d), set()) and data.is_operating(bid, pid, d):
                        non_absent_eligible_days += 1
                    if pol is not None and pol.policy_type == "FLEXIBLE":
                        flex_offs_min = max(flex_offs_min, pol.offs_per_week)
                emp_max_work_days = max(0, non_absent_eligible_days - max(0, flex_offs_min - guaranteed_offs))
                max_supply_emp_days += emp_max_work_days

            if max_supply_emp_days < required_emp_days:
                conflicts.append(
                    DeterministicConflict(
                        code="WEEKLY_STAFFING_POOL_DEFICIT",
                        severity="ERROR",
                        category="WEEKLY_OFF_POLICY",
                        message=(
                            f"ISO week {iso_year}-W{iso_week:02d} ({wdates[0]}..{wdates[-1]}) for ({bid}, {pid}) "
                            f"needs {required_emp_days} employee-days, but at most {max_supply_emp_days} "
                            "employee-days remain after weekly offs and approved absences."
                        ),
                        conflict_date=wdates[0],
                        brand_id=bid,
                        process_id=pid,
                        required_value=float(required_emp_days),
                        actual_value=float(max_supply_emp_days),
                    )
                )

    # 4. Fallback summary when infeasibility is caused by multi-constraint coupling
    if not conflicts:
        conflicts.append(
            DeterministicConflict(
                code="COUPLED_SCHEDULING_INFEASIBILITY",
                severity="ERROR",
                category="SOLVER",
                message=(
                    "No valid STRICT schedule satisfies all simultaneous hard constraints "
                    "(coverage, daily/weekly capacity, shift rest, absences, and weekly-off limits). "
                    "Inspect zero-slack operating days or run DIAGNOSTIC mode to inspect minimal shortages."
                ),
                details={
                    "zero_slack_sample": [
                        {"date": d.isoformat(), "brand_id": b, "process_id": p, "min_staff": ms}
                        for d, b, p, ms, _ in tight_slots[:10]
                    ]
                },
            )
        )

    return conflicts
