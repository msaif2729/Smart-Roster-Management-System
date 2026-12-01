"""Single-Model, Single-Solve OR-Tools CP-SAT Solver for V2 (Step 2).

Design guarantees:
- Builds ONE CpModel and calls CpSolver.Solve(model) at most ONCE per request
  (no multi-stage lexicographic optimization and no secondary diagnostic re-solve).
- Mandatory hard constraints always take priority over employee preferences:
  1. Absence precedence & daily status partition (WORK / WEEKLY_OFF / HOLIDAY / UNSCHEDULED).
  2. Exactly one shift template per WORK day & consecutive-day rest >= min_rest_hours.
  3. Active assignment + active qualification gating; multi-brand/multi-process support.
  4. Workload packing <= shift net minutes, daily capacity, and weekly/partial-week capacity.
  5. Explicit weekly_off_policies override scheduling_defaults; FIXED weekday & holiday
     replacement-off rollover rules (never auto-approving comp_offs); FLEXIBLE [min, max]
     bounds resolved with explicit `is not None`; partial weeks never force artificial offs.
  6. Hard coverage requirements in STRICT mode; optional shortage slack in DIAGNOSTIC mode
     (always marked non-publishable).
- Simple soft employee weekly-off preferences (PREFERRED_OFF) allow alternative weekly-off
  days when hard constraints require the preferred date, and record per-preference outcomes
  with deterministic unsatisfied reasons.
- When STRICT returns INFEASIBLE, runs pure deterministic input analysis (diagnostics.py)
  and never returns a valid or publishable roster.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from ortools.sat.python import cp_model

from app.solver.capacity_utils import (
    compute_weekly_capacity_limit_minutes,
    group_dates_by_iso_week,
)
from app.solver.model_builder import PriorMonthEmployeeContext
from app.solver_v2.data_loader import V2SchedulingInputData, WeeklyOffPreferenceData
from app.solver_v2.diagnostics import DeterministicConflict, analyze_infeasibility_deterministically
from app.solver_v2.pre_validator import PreSolverValidationResult, validate_v2_scheduling_data


VALID_MODES = {"STRICT", "DIAGNOSTIC"}
VALID_HOLIDAY_ROLLOVER_POLICIES = {"COMPENSATORY_ROLLOVER", "HOLIDAY_PRECEDENCE"}
_STATUS_NAMES = {
    cp_model.OPTIMAL: "OPTIMAL",
    cp_model.FEASIBLE: "FEASIBLE",
    cp_model.INFEASIBLE: "INFEASIBLE",
    cp_model.MODEL_INVALID: "MODEL_INVALID",
    cp_model.UNKNOWN: "UNKNOWN",
}
_SOLUTION_STATUSES = {"OPTIMAL", "FEASIBLE"}


class V2PreSolverValidationError(ValueError):
    """Raised when V2 pre-solver validation detects blocking configuration errors."""

    def __init__(self, validation_result: PreSolverValidationResult):
        self.validation_result = validation_result
        codes = ", ".join(sorted(validation_result.error_codes))
        super().__init__(
            f"V2 pre-solver validation failed with {len(validation_result.blocking_errors)} "
            f"blocking error(s): [{codes}]"
        )


@dataclass
class V2SolverConfig:
    """Configuration for building and solving the single-model V2 CP-SAT roster."""

    mode: str = "STRICT"  # 'STRICT' or 'DIAGNOSTIC'
    allow_multi_brand_per_shift: bool = True
    max_brands_per_employee_per_day: Optional[int] = None
    holiday_on_fixed_off_policy: str = "COMPENSATORY_ROLLOVER"
    max_time_in_seconds: float = 30.0
    num_workers: int = 8
    random_seed: Optional[int] = None
    relative_gap_limit: Optional[float] = None
    extra_sat_parameters: Dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if self.mode not in VALID_MODES:
            raise ValueError(f"Unsupported mode '{self.mode}'. Expected {sorted(VALID_MODES)}.")
        if self.holiday_on_fixed_off_policy not in VALID_HOLIDAY_ROLLOVER_POLICIES:
            raise ValueError(
                f"Unsupported holiday_on_fixed_off_policy '{self.holiday_on_fixed_off_policy}'."
            )
        if self.max_brands_per_employee_per_day is not None and self.max_brands_per_employee_per_day < 1:
            raise ValueError("max_brands_per_employee_per_day must be >= 1 when specified.")
        if self.max_time_in_seconds <= 0:
            raise ValueError("max_time_in_seconds must be > 0.")
        if self.num_workers < 1:
            raise ValueError("num_workers must be >= 1.")
        if self.relative_gap_limit is not None and self.relative_gap_limit < 0:
            raise ValueError("relative_gap_limit must be >= 0.")


@dataclass
class ExtractedDaySchedule:
    employee_id: str
    work_date: date
    status: str  # WORK, WEEKLY_OFF, LEAVE, COMP_OFF, HOLIDAY, UNAVAILABLE, UNSCHEDULED
    shift_id: Optional[str] = None
    assigned_hours: float = 0.0
    assigned_minutes: int = 0
    shift_net_hours: float = 0.0
    shift_net_minutes: int = 0
    buffer_hours: float = 0.0
    buffer_minutes: int = 0
    absence_source_id: Optional[str] = None


@dataclass
class ExtractedProcessAssignment:
    employee_id: str
    work_date: date
    brand_id: str
    process_id: str
    shift_id: str
    assignment_status: str = "WORK"
    assigned_hours: float = 0.0
    assigned_minutes: int = 0
    is_backup: bool = False
    assignment_role: str = "PRIMARY"


@dataclass
class ExtractedCoverageShortage:
    brand_id: str
    process_id: str
    work_date: date
    required_min_staff: int
    assigned_staff: int
    shortage_headcount: int
    conflict_code: str = "COVERAGE_SHORTAGE_HEADCOUNT"
    severity: str = "ERROR"


@dataclass
class ProposedReplacementOffRequirement:
    employee_id: str
    holiday_date: date
    holiday_id: Optional[str]
    holiday_name: Optional[str]
    status: str = "PENDING_MANAGER_SELECTION"
    auto_approved_comp_off: bool = False
    is_carried_over: bool = False
    eligible_candidate_dates: List[date] = field(default_factory=list)
    requires_carry_forward_review: bool = False
    reason: str = "PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF"
    obligation_id: Optional[int] = None
    selected_replacement_date: Optional[date] = None


@dataclass
class V2PreferenceOutcome:
    """Satisfaction outcome for one active PREFERRED_OFF record."""

    preference_id: str
    employee_id: str
    weekday: Optional[int]
    specific_date: Optional[date]
    weight: int
    target_dates: List[date] = field(default_factory=list)
    satisfied_dates: List[date] = field(default_factory=list)
    missed_dates: List[date] = field(default_factory=list)
    satisfied: bool = True
    unsatisfied_reasons: Dict[str, str] = field(default_factory=dict)


@dataclass
class V2SolveResult:
    mode: str
    status: str  # OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN, MODEL_INVALID
    has_solution: bool
    solver_feasible: bool
    solver_optimal: bool
    is_publishable: bool  # Always False until Step 3 independent validator confirms
    objective_value: Optional[float]
    best_objective_bound: Optional[float]
    runtime_seconds: float
    wall_time_seconds: float
    solve_calls: int  # Explicitly verifies single Solve() call invariant
    num_conflicts: int = 0
    num_branches: int = 0
    model_validation_message: str = ""
    day_schedules: List[ExtractedDaySchedule] = field(default_factory=list)
    assignments: List[ExtractedProcessAssignment] = field(default_factory=list)
    coverage_shortages: List[ExtractedCoverageShortage] = field(default_factory=list)
    replacement_off_requirements: List[ProposedReplacementOffRequirement] = field(default_factory=list)
    preference_outcomes: List[V2PreferenceOutcome] = field(default_factory=list)
    deterministic_conflicts: List[DeterministicConflict] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class BuiltV2Model:
    model: cp_model.CpModel
    data: V2SchedulingInputData
    config: V2SolverConfig
    pre_validation: PreSolverValidationResult

    work: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    off: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    holiday: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    unsched: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    shift: Dict[Tuple[str, date, str], cp_model.IntVar] = field(default_factory=dict)
    alloc: Dict[Tuple[str, date, str, str], cp_model.IntVar] = field(default_factory=dict)
    brand_on: Dict[Tuple[str, date, str], cp_model.IntVar] = field(default_factory=dict)
    shortage: Dict[Tuple[str, str, date], cp_model.IntVar] = field(default_factory=dict)
    pref_missed: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    pref_weights: Dict[Tuple[str, date], int] = field(default_factory=dict)
    replacement_off_requirements: List[ProposedReplacementOffRequirement] = field(default_factory=list)


def _effective_brand_cap(config: V2SolverConfig) -> Optional[int]:
    if not config.allow_multi_brand_per_shift:
        if config.max_brands_per_employee_per_day is not None:
            return min(1, config.max_brands_per_employee_per_day)
        return 1
    return config.max_brands_per_employee_per_day


def _build_replacement_candidates(
    data: V2SchedulingInputData,
    emp_id: str,
    holiday_date: date,
) -> List[date]:
    candidates: List[date] = []
    for d in data.dates:
        if d < holiday_date:
            continue
        if data.get_absence(emp_id, d) is not None or data.is_public_holiday(d):
            continue
        pol = data.get_weekly_off_policy(emp_id, d)
        if pol is not None and pol.policy_type == "FIXED" and d.weekday() in pol.fixed_weekdays:
            continue
        candidates.append(d)
    return candidates


def build_v2_cp_model(
    data: V2SchedulingInputData,
    config: Optional[V2SolverConfig] = None,
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
) -> BuiltV2Model:
    """Build the single OR-Tools CP-SAT model from validated V2 inputs."""
    cfg = config or V2SolverConfig()
    cfg.validate()

    pre_val = validate_v2_scheduling_data(data)
    if not pre_val.is_valid:
        raise V2PreSolverValidationError(pre_val)

    built = BuiltV2Model(
        model=cp_model.CpModel(),
        data=data,
        config=cfg,
        pre_validation=pre_val,
    )
    model = built.model
    emp_ids = sorted(data.employees.keys())
    shift_ids = sorted(data.shifts.keys())
    brand_cap = _effective_brand_cap(cfg)
    prior_ctx = prior_month_context or {}
    weeks = group_dates_by_iso_week(data.dates)

    # -------------------------------------------------------------------------
    # 1. Decision Variables
    # -------------------------------------------------------------------------
    for emp_id in emp_ids:
        for d in data.dates:
            tag = f"{emp_id}_{d.isoformat()}"
            built.work[(emp_id, d)] = model.NewBoolVar(f"work_{tag}")
            built.off[(emp_id, d)] = model.NewBoolVar(f"off_{tag}")
            built.holiday[(emp_id, d)] = model.NewBoolVar(f"hol_{tag}")
            built.unsched[(emp_id, d)] = model.NewBoolVar(f"unsch_{tag}")
            for s_id in shift_ids:
                built.shift[(emp_id, d, s_id)] = model.NewBoolVar(f"shift_{tag}_{s_id}")

            # Only admit allocations where active assignment, active qualification, AND operating process hold
            for bid, pid in sorted(data.daily_eligibility.get((emp_id, d), set())):
                if data.is_operating(bid, pid, d):
                    built.alloc[(emp_id, d, bid, pid)] = model.NewBoolVar(f"alloc_{tag}_{bid}_{pid}")

    if cfg.mode == "DIAGNOSTIC":
        for d in data.dates:
            for bid, pid in sorted(data.operating_processes.get(d, set())):
                min_staff = data.daily_coverage[(bid, pid, d)][0]
                built.shortage[(bid, pid, d)] = model.NewIntVar(
                    0, max(0, min_staff), f"shortage_{bid}_{pid}_{d.isoformat()}"
                )

    # -------------------------------------------------------------------------
    # 2. Hard Constraint H1: Absences, Public Holiday Bounds & Status Partition
    # -------------------------------------------------------------------------
    for emp_id in emp_ids:
        for d in data.dates:
            w = built.work[(emp_id, d)]
            o = built.off[(emp_id, d)]
            h = built.holiday[(emp_id, d)]
            u = built.unsched[(emp_id, d)]
            if not data.is_public_holiday(d):
                model.Add(h == 0)
            if data.get_absence(emp_id, d) is not None:
                model.Add(w == 0)
                model.Add(o == 0)
                model.Add(h == 0)
                model.Add(u == 0)
            else:
                model.Add(w + o + h + u == 1)

    # -------------------------------------------------------------------------
    # 3. Hard Constraint H2/H3/H4: Shift Linking, Packing, Daily Capacity & Brand Cap
    # -------------------------------------------------------------------------
    for emp_id in emp_ids:
        for d in data.dates:
            w = built.work[(emp_id, d)]
            s_vars = [built.shift[(emp_id, d, s_id)] for s_id in shift_ids]
            model.Add(sum(s_vars) == w)

            day_allocs_by_brand: Dict[str, List[cp_model.IntVar]] = {}
            day_allocs: List[cp_model.IntVar] = []
            workload_terms: List[cp_model.LinearExpr] = []

            for bid, pid in sorted(data.daily_eligibility.get((emp_id, d), set())):
                if not data.is_operating(bid, pid, d):
                    continue
                a_var = built.alloc[(emp_id, d, bid, pid)]
                day_allocs.append(a_var)
                day_allocs_by_brand.setdefault(bid, []).append(a_var)
                model.Add(a_var <= w)
                req_hours = data.daily_coverage[(bid, pid, d)][2]
                workload_terms.append(a_var * int(round(req_hours * 60)))

            if day_allocs:
                model.Add(w <= sum(day_allocs))
            else:
                model.Add(w == 0)

            if brand_cap is not None and day_allocs_by_brand:
                b_vars: List[cp_model.IntVar] = []
                for bid, b_allocs in sorted(day_allocs_by_brand.items()):
                    b_var = model.NewBoolVar(f"brand_{emp_id}_{d.isoformat()}_{bid}")
                    built.brand_on[(emp_id, d, bid)] = b_var
                    b_vars.append(b_var)
                    for a_var in b_allocs:
                        model.Add(a_var <= b_var)
                    model.Add(b_var <= sum(b_allocs))
                model.Add(sum(b_vars) <= brand_cap)

            shift_net_expr = cp_model.LinearExpr.Sum(
                [built.shift[(emp_id, d, s_id)] * data.shifts[s_id].net_work_minutes for s_id in shift_ids]
            )
            workload_expr = cp_model.LinearExpr.Sum(workload_terms) if workload_terms else 0
            model.Add(workload_expr <= shift_net_expr)

            cap_d = data.get_capacity(emp_id, d)
            if cap_d is not None:
                model.Add(shift_net_expr <= int(round(cap_d.max_hours_per_day * 60)))

    # -------------------------------------------------------------------------
    # 4. Hard Constraint H5: Consecutive-Day Shift Rest (>= min_rest_hours)
    # -------------------------------------------------------------------------
    ordered_dates = sorted(data.dates)
    for emp_id in emp_ids:
        if ordered_dates and emp_id in data.day_0_shifts:
            d1 = ordered_dates[0]
            hist_s0 = data.day_0_shifts[emp_id]
            cap_d1 = data.get_capacity(emp_id, d1)
            if cap_d1 is not None:
                min_rest_m = int(round(cap_d1.min_rest_hours_between_shifts * 60))
                for s2_id in shift_ids:
                    if int(round(data.get_rest_hours(hist_s0.shift_id, s2_id) * 60)) < min_rest_m:
                        model.Add(built.shift[(emp_id, d1, s2_id)] == 0)

        for idx in range(1, len(ordered_dates)):
            d_prev = ordered_dates[idx - 1]
            d_curr = ordered_dates[idx]
            cap_curr = data.get_capacity(emp_id, d_curr)
            if cap_curr is None:
                continue
            min_rest_m = int(round(cap_curr.min_rest_hours_between_shifts * 60))
            for s1_id in shift_ids:
                for s2_id in shift_ids:
                    if int(round(data.get_rest_hours(s1_id, s2_id) * 60)) < min_rest_m:
                        model.Add(
                            built.shift[(emp_id, d_prev, s1_id)]
                            + built.shift[(emp_id, d_curr, s2_id)]
                            <= 1
                        )

    # -------------------------------------------------------------------------
    # 5. Hard Constraint H6: Weekly & Prorated Partial/Boundary-Week Capacity
    # -------------------------------------------------------------------------
    for emp_id in emp_ids:
        ctx = prior_ctx.get(emp_id)

        def _weekly_cap(d: date, _eid: str = emp_id) -> Optional[int]:
            cap_d = data.get_capacity(_eid, d)
            return int(round(cap_d.max_hours_per_week * 60)) if cap_d is not None else None

        for idx, (_yr, _wk, wdates) in enumerate(weeks):
            has_hist = ctx is not None and ctx.has_published_history
            prior_days = ctx.boundary_week_prior_days if ctx is not None else 0
            prior_cap_mins = ctx.boundary_week_prior_weekly_cap_minutes if ctx is not None else None
            wk_cap_mins, uses_hist = compute_weekly_capacity_limit_minutes(
                wdates,
                is_first_week=(idx == 0),
                has_published_history=has_hist,
                boundary_week_prior_days=prior_days,
                boundary_week_prior_weekly_cap_minutes=prior_cap_mins,
                resolve_daily_weekly_cap_minutes=_weekly_cap,
            )
            month_work_expr = cp_model.LinearExpr.Sum(
                [
                    built.shift[(emp_id, d, s_id)] * data.shifts[s_id].net_work_minutes
                    for d in wdates
                    for s_id in shift_ids
                ]
            )
            if uses_hist and ctx is not None:
                model.Add(ctx.boundary_week_actual_work_minutes + month_work_expr <= wk_cap_mins)
            else:
                model.Add(month_work_expr <= wk_cap_mins)

    # -------------------------------------------------------------------------
    # 6. Hard Constraint H7: Weekly-Off Rules (Overrides + Defaults + Fixed Rollovers)
    # -------------------------------------------------------------------------
    for emp_id in emp_ids:
        ctx = prior_ctx.get(emp_id)
        if ctx is not None:
            for ob in ctx.carried_pending_replacement_offs:
                if ob.status == "PENDING_MANAGER_SELECTION":
                    cands = _build_replacement_candidates(data, emp_id, ob.holiday_date)
                    built.replacement_off_requirements.append(
                        ProposedReplacementOffRequirement(
                            employee_id=emp_id,
                            holiday_date=ob.holiday_date,
                            holiday_id=ob.holiday_id,
                            holiday_name=ob.holiday_name,
                            status="PENDING_MANAGER_SELECTION",
                            auto_approved_comp_off=False,
                            is_carried_over=True,
                            eligible_candidate_dates=cands,
                            requires_carry_forward_review=(len(cands) == 0),
                            reason=ob.reason,
                            obligation_id=ob.obligation_id,
                            selected_replacement_date=ob.selected_replacement_date,
                        )
                    )

        fixed_off_dates: Set[date] = set()
        for d in ordered_dates:
            pol_d = data.get_weekly_off_policy(emp_id, d)
            if pol_d is None:
                continue
            if pol_d.policy_type == "FIXED":
                if d.weekday() in pol_d.fixed_weekdays:
                    fixed_off_dates.add(d)
                    model.Add(built.work[(emp_id, d)] == 0)
                    model.Add(built.unsched[(emp_id, d)] == 0)
                    if data.get_absence(emp_id, d) is not None:
                        model.Add(built.off[(emp_id, d)] == 0)
                        model.Add(built.holiday[(emp_id, d)] == 0)
                    elif data.is_public_holiday(d):
                        model.Add(built.holiday[(emp_id, d)] == 1)
                        model.Add(built.off[(emp_id, d)] == 0)
                        if cfg.holiday_on_fixed_off_policy == "COMPENSATORY_ROLLOVER":
                            hol = data.public_holidays[d]
                            cands = _build_replacement_candidates(data, emp_id, d)
                            built.replacement_off_requirements.append(
                                ProposedReplacementOffRequirement(
                                    employee_id=emp_id,
                                    holiday_date=d,
                                    holiday_id=hol.holiday_id,
                                    holiday_name=hol.holiday_name,
                                    status="PENDING_MANAGER_SELECTION",
                                    auto_approved_comp_off=False,
                                    is_carried_over=False,
                                    eligible_candidate_dates=cands,
                                    requires_carry_forward_review=(len(cands) == 0),
                                    reason="PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF",
                                )
                            )
                    else:
                        model.Add(built.off[(emp_id, d)] == 1)
                        model.Add(built.holiday[(emp_id, d)] == 0)
                else:
                    model.Add(built.off[(emp_id, d)] == 0)

        # Enforce weekly min/max bounds for FLEXIBLE policy weeks; partial weeks avoid artificial forced offs
        for idx, (_yr, _wk, wdates) in enumerate(weeks):
            pols_in_week = [data.get_weekly_off_policy(emp_id, d) for d in wdates]
            flex_non_absent_days = [
                d for d, p in zip(wdates, pols_in_week)
                if p is not None and p.policy_type == "FLEXIBLE" and data.get_absence(emp_id, d) is None
            ]
            if not flex_non_absent_days:
                continue

            # Resolve conservative min/max across active policies in the ISO week (explicit None safe)
            flex_pols = [p for p in pols_in_week if p is not None and p.policy_type == "FLEXIBLE"]
            min_offs_req = max(p.offs_per_week for p in flex_pols)
            max_offs_allowed = max(p.effective_max_offs_per_week for p in flex_pols)

            # Complete 7-day calendar week (or first week completed by published prior history)
            is_complete_week = (
                len(wdates) == 7
                or (idx == 0 and ctx is not None and ctx.has_published_history and ctx.boundary_week_prior_days + len(wdates) == 7)
            )
            prior_offs = (
                ctx.boundary_week_actual_offs
                if (idx == 0 and ctx is not None and ctx.has_published_history)
                else 0
            )
            fixed_unpreempted_in_week = sum(
                1 for d in wdates
                if d in fixed_off_dates and data.get_absence(emp_id, d) is None and not data.is_public_holiday(d)
            )
            fixed_preempted_in_week = sum(
                1 for d in wdates
                if d in fixed_off_dates and (data.get_absence(emp_id, d) is not None or data.is_public_holiday(d))
            )

            flex_off_expr = cp_model.LinearExpr.Sum([built.off[(emp_id, d)] for d in flex_non_absent_days])
            total_week_offs = flex_off_expr + fixed_unpreempted_in_week + prior_offs

            if is_complete_week:
                eff_min = max(0, min_offs_req - fixed_preempted_in_week)
                max_achievable = fixed_unpreempted_in_week + prior_offs + len(flex_non_absent_days)
                eff_min = min(eff_min, max_achievable)
                eff_max = max(eff_min, max_offs_allowed)
                model.Add(total_week_offs >= eff_min)
                model.Add(total_week_offs <= eff_max)
            else:
                # Partial leading/trailing week: never force artificial weekday offs; enforce upper bound only
                eff_max = max(fixed_unpreempted_in_week + prior_offs, max_offs_allowed)
                model.Add(total_week_offs <= eff_max)

    # -------------------------------------------------------------------------
    # 7. Hard Constraint H8: Coverage Requirements
    # -------------------------------------------------------------------------
    for d in ordered_dates:
        for bid, pid in sorted(data.operating_processes.get(d, set())):
            min_staff, max_staff, _req_hours = data.daily_coverage[(bid, pid, d)]
            assigned_vars = [
                built.alloc[(emp_id, d, bid, pid)]
                for emp_id in emp_ids
                if (emp_id, d, bid, pid) in built.alloc
            ]
            staff_expr = cp_model.LinearExpr.Sum(assigned_vars) if assigned_vars else 0
            if cfg.mode == "STRICT":
                model.Add(staff_expr >= min_staff)
            else:
                model.Add(staff_expr + built.shortage[(bid, pid, d)] >= min_staff)

            if max_staff is not None:
                model.Add(staff_expr <= max_staff)

    # -------------------------------------------------------------------------
    # 8. Soft Employee Weekly-Off Preferences (PREFERRED_OFF; Simple Linear Penalty)
    # -------------------------------------------------------------------------
    for pref in data.weekly_off_preferences:
        if pref.employee_id not in data.employees:
            continue
        for td in pref.target_dates:
            if (pref.employee_id, td) not in built.off:
                continue
            key = (pref.employee_id, td)
            built.pref_weights[key] = max(built.pref_weights.get(key, 0), max(1, int(pref.weight)))
            if key not in built.pref_missed:
                miss_var = model.NewBoolVar(f"pref_miss_{pref.employee_id}_{td.isoformat()}")
                model.Add(miss_var >= 1 - built.off[key])
                built.pref_missed[key] = miss_var

    # -------------------------------------------------------------------------
    # 9. Single-Level Linear Objective Function
    # -------------------------------------------------------------------------
    obj_terms: List[cp_model.LinearExpr] = []
    if cfg.mode == "DIAGNOSTIC":
        for sh_var in built.shortage.values():
            obj_terms.append(sh_var * 100_000)

    for key, miss_var in sorted(built.pref_missed.items()):
        w = built.pref_weights[key]
        obj_terms.append(miss_var * (5 * w))

    for w_var in built.work.values():
        obj_terms.append(w_var * 2)

    for a_var in built.alloc.values():
        obj_terms.append(a_var * 1)

    model.Minimize(cp_model.LinearExpr.Sum(obj_terms) if obj_terms else 0)
    return built


def _classify_unsatisfied_preference_reason(
    data: V2SchedulingInputData,
    emp_id: str,
    target_date: date,
    day_status: str,
    active_assignments_on_day: List[Tuple[str, str]],
) -> str:
    """Determine why a PREFERRED_OFF target date was not assigned WEEKLY_OFF."""
    if data.get_absence(emp_id, target_date) is not None or day_status in {"LEAVE", "COMP_OFF", "UNAVAILABLE"}:
        abs_rec = data.get_absence(emp_id, target_date)
        return f"ABSENCE_BLOCKED ({abs_rec.absence_type} {abs_rec.source_id})" if abs_rec else "ABSENCE_BLOCKED"
    if data.is_public_holiday(target_date) or day_status == "HOLIDAY":
        return "PUBLIC_HOLIDAY_ON_DATE"
    pol = data.get_weekly_off_policy(emp_id, target_date)
    if pol is not None and pol.policy_type == "FIXED" and target_date.weekday() not in pol.fixed_weekdays:
        return f"FIXED_WEEKLY_OFF_CONFLICT (policy {pol.policy_id or 'FIXED'} fixes weekdays {pol.fixed_weekdays})"
    if day_status == "WORK":
        if active_assignments_on_day:
            bps = ", ".join(f"{b}/{p}" for b, p in active_assignments_on_day)
            return f"COVERAGE_REQUIRED_CONFLICT (scheduled WORK on {bps})"
        return "COVERAGE_REQUIRED_CONFLICT"
    return "WEEKLY_OFF_MAX_BOUND_OR_UNSCHEDULED"


def _evaluate_preferences(
    data: V2SchedulingInputData,
    day_status_map: Dict[Tuple[str, date], str],
    alloc_by_ed: Dict[Tuple[str, date], List[Tuple[str, str]]],
) -> List[V2PreferenceOutcome]:
    outcomes: List[V2PreferenceOutcome] = []
    for pref in data.weekly_off_preferences:
        sat_dates: List[date] = []
        miss_dates: List[date] = []
        reasons: Dict[str, str] = {}
        for td in pref.target_dates:
            st = day_status_map.get((pref.employee_id, td), "UNSCHEDULED")
            if st == "WEEKLY_OFF":
                sat_dates.append(td)
            else:
                miss_dates.append(td)
                reasons[td.isoformat()] = _classify_unsatisfied_preference_reason(
                    data,
                    pref.employee_id,
                    td,
                    st,
                    alloc_by_ed.get((pref.employee_id, td), []),
                )
        outcomes.append(
            V2PreferenceOutcome(
                preference_id=pref.preference_id,
                employee_id=pref.employee_id,
                weekday=pref.weekday,
                specific_date=pref.specific_date,
                weight=pref.weight,
                target_dates=list(pref.target_dates),
                satisfied_dates=sat_dates,
                missed_dates=miss_dates,
                satisfied=(len(miss_dates) == 0),
                unsatisfied_reasons=reasons,
            )
        )
    return outcomes


def solve_v2_roster(
    data: V2SchedulingInputData,
    config: Optional[V2SolverConfig] = None,
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
) -> V2SolveResult:
    """Build ONE CP-SAT model and execute AT MOST ONE Solve() call.

    - Pre-solver validation errors raise ``V2PreSolverValidationError``.
    - STRICT INFEASIBLE never triggers a second CP-SAT solve; deterministic
      diagnostics populate ``deterministic_conflicts`` cleanly.
    - DIAGNOSTIC mode always sets ``is_publishable = False``.
    """
    start_ts = time.perf_counter()
    cfg = config or V2SolverConfig()
    cfg.validate()

    built = build_v2_cp_model(data, cfg, prior_month_context=prior_month_context)
    warnings: List[str] = [w.message for w in built.pre_validation.warnings]
    if cfg.mode == "DIAGNOSTIC":
        warnings.append(
            "Solved in DIAGNOSTIC mode. Diagnostic rosters are non-publishable."
        )

    validation_msg = built.model.Validate()
    if validation_msg:
        elapsed = round(time.perf_counter() - start_ts, 4)
        return V2SolveResult(
            mode=cfg.mode,
            status="MODEL_INVALID",
            has_solution=False,
            solver_feasible=False,
            solver_optimal=False,
            is_publishable=False,
            objective_value=None,
            best_objective_bound=None,
            runtime_seconds=elapsed,
            wall_time_seconds=0.0,
            solve_calls=0,
            model_validation_message=validation_msg,
            replacement_off_requirements=built.replacement_off_requirements,
            warnings=warnings + [f"CP-SAT model invalid: {validation_msg}"],
        )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(cfg.max_time_in_seconds)
    solver.parameters.num_workers = int(cfg.num_workers)
    if cfg.random_seed is not None:
        solver.parameters.random_seed = int(cfg.random_seed)
    if cfg.relative_gap_limit is not None:
        solver.parameters.relative_gap_limit = float(cfg.relative_gap_limit)
    for k, v in cfg.extra_sat_parameters.items():
        if not hasattr(solver.parameters, k):
            raise ValueError(f"Unsupported OR-Tools SatParameters field '{k}'.")
        setattr(solver.parameters, k, v)

    # Single Solve() call
    raw_status = solver.Solve(built.model)
    solve_calls = 1
    status_str = _STATUS_NAMES.get(raw_status, "UNKNOWN")
    elapsed = round(time.perf_counter() - start_ts, 4)

    if status_str not in _SOLUTION_STATUSES:
        det_conflicts = analyze_infeasibility_deterministically(
            data,
            allow_multi_brand_per_shift=cfg.allow_multi_brand_per_shift,
            max_brands_per_employee_per_day=cfg.max_brands_per_employee_per_day,
        )
        return V2SolveResult(
            mode=cfg.mode,
            status=status_str,
            has_solution=False,
            solver_feasible=False,
            solver_optimal=False,
            is_publishable=False,
            objective_value=None,
            best_objective_bound=None,
            runtime_seconds=elapsed,
            wall_time_seconds=round(float(solver.WallTime()), 4),
            solve_calls=solve_calls,
            num_conflicts=int(solver.NumConflicts()),
            num_branches=int(solver.NumBranches()),
            replacement_off_requirements=built.replacement_off_requirements,
            deterministic_conflicts=det_conflicts,
            warnings=warnings,
        )

    # Extract schedules, process allocations, shortages, and preference outcomes
    emp_ids = sorted(data.employees.keys())
    shift_ids = sorted(data.shifts.keys())
    day_schedules: List[ExtractedDaySchedule] = []
    assignments: List[ExtractedProcessAssignment] = []
    day_status_map: Dict[Tuple[str, date], str] = {}
    alloc_by_ed: Dict[Tuple[str, date], List[Tuple[str, str]]] = {}

    for emp_id in emp_ids:
        for d in sorted(data.dates):
            absence = data.get_absence(emp_id, d)
            if absence is not None:
                st = absence.absence_type
                day_status_map[(emp_id, d)] = st
                day_schedules.append(
                    ExtractedDaySchedule(
                        employee_id=emp_id,
                        work_date=d,
                        status=st,
                        absence_source_id=absence.source_id,
                    )
                )
                continue

            if solver.Value(built.work[(emp_id, d)]) == 1:
                st = "WORK"
                chosen_shift = next(
                    s_id for s_id in shift_ids if solver.Value(built.shift[(emp_id, d, s_id)]) == 1
                )
                s_data = data.shifts[chosen_shift]
                day_allocs: List[Tuple[str, str]] = []
                total_mins = 0
                for bid, pid in sorted(data.daily_eligibility.get((emp_id, d), set())):
                    if (emp_id, d, bid, pid) in built.alloc and solver.Value(built.alloc[(emp_id, d, bid, pid)]) == 1:
                        req_hrs = data.daily_coverage[(bid, pid, d)][2]
                        proc_mins = int(round(req_hrs * 60))
                        total_mins += proc_mins
                        role = data.get_assignment_type(emp_id, d, bid, pid)
                        day_allocs.append((bid, pid))
                        assignments.append(
                            ExtractedProcessAssignment(
                                employee_id=emp_id,
                                work_date=d,
                                brand_id=bid,
                                process_id=pid,
                                shift_id=chosen_shift,
                                assignment_status="WORK",
                                assigned_hours=round(proc_mins / 60.0, 2),
                                assigned_minutes=proc_mins,
                                is_backup=(role == "BACKUP"),
                                assignment_role=role,
                            )
                        )
                alloc_by_ed[(emp_id, d)] = day_allocs
                buf_mins = max(0, s_data.net_work_minutes - total_mins)
                day_status_map[(emp_id, d)] = st
                day_schedules.append(
                    ExtractedDaySchedule(
                        employee_id=emp_id,
                        work_date=d,
                        status=st,
                        shift_id=chosen_shift,
                        assigned_hours=round(total_mins / 60.0, 2),
                        assigned_minutes=total_mins,
                        shift_net_hours=s_data.net_work_hours,
                        shift_net_minutes=s_data.net_work_minutes,
                        buffer_hours=round(buf_mins / 60.0, 2),
                        buffer_minutes=buf_mins,
                    )
                )
            elif solver.Value(built.off[(emp_id, d)]) == 1:
                day_status_map[(emp_id, d)] = "WEEKLY_OFF"
                day_schedules.append(ExtractedDaySchedule(emp_id, d, "WEEKLY_OFF"))
            elif solver.Value(built.holiday[(emp_id, d)]) == 1:
                day_status_map[(emp_id, d)] = "HOLIDAY"
                day_schedules.append(ExtractedDaySchedule(emp_id, d, "HOLIDAY"))
            else:
                day_status_map[(emp_id, d)] = "UNSCHEDULED"
                day_schedules.append(ExtractedDaySchedule(emp_id, d, "UNSCHEDULED"))

    shortages: List[ExtractedCoverageShortage] = []
    if cfg.mode == "DIAGNOSTIC":
        for (bid, pid, d), sh_var in sorted(built.shortage.items(), key=lambda item: (item[0][2], item[0][0], item[0][1])):
            sh_val = int(solver.Value(sh_var))
            if sh_val > 0:
                min_staff = data.daily_coverage[(bid, pid, d)][0]
                assigned_cnt = sum(
                    1
                    for emp_id in emp_ids
                    if (emp_id, d, bid, pid) in built.alloc and solver.Value(built.alloc[(emp_id, d, bid, pid)]) == 1
                )
                shortages.append(
                    ExtractedCoverageShortage(
                        brand_id=bid,
                        process_id=pid,
                        work_date=d,
                        required_min_staff=min_staff,
                        assigned_staff=assigned_cnt,
                        shortage_headcount=sh_val,
                    )
                )

    pref_outcomes = _evaluate_preferences(data, day_status_map, alloc_by_ed)

    return V2SolveResult(
        mode=cfg.mode,
        status=status_str,
        has_solution=True,
        solver_feasible=True,
        solver_optimal=(status_str == "OPTIMAL"),
        is_publishable=False,  # Independent Step 3 validation required; DIAGNOSTIC never publishable
        objective_value=round(float(solver.ObjectiveValue()), 4),
        best_objective_bound=round(float(solver.BestObjectiveBound()), 4),
        runtime_seconds=elapsed,
        wall_time_seconds=round(float(solver.WallTime()), 4),
        solve_calls=solve_calls,
        num_conflicts=int(solver.NumConflicts()),
        num_branches=int(solver.NumBranches()),
        day_schedules=day_schedules,
        assignments=assignments,
        coverage_shortages=shortages,
        replacement_off_requirements=built.replacement_off_requirements,
        preference_outcomes=pref_outcomes,
        warnings=warnings,
    )
