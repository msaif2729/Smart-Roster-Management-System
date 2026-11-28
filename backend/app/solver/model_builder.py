"""CP-SAT Model Builder for DataStraw Smart Roster Management System (Module 3 Step 4).

Builds the Google OR-Tools CP-SAT model (variables, H1-H12 hard constraints,
weekly-off cumulative entitlement ledger, and linear objective terms) strictly
from validated SchedulingInputData.

Key Design Guarantees:
- Runs PreSolverValidationResult check prior to creating model variables.
- Never mutates Data Loader inputs or modifies PostgreSQL records.
- Uses integer minutes and exact integer sevenths to eliminate rounding drift.
- Enforces single unified cumulative weekly-off entitlement ledger without
  double-counting weekly vs. monthly floors.
- Generates pending ProposedReplacementOffRequirement records for holidays on
  FIXED weekly offs without auto-scheduling or auto-approving comp-offs.
- Does NOT invoke CpSolver execution/orchestration (reserved for Step 5).
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

from ortools.sat.python import cp_model

from app.solver.capacity_utils import (
    compute_weekly_capacity_limit_minutes,
    group_dates_by_iso_week,
)
from app.solver.data_loader import SchedulingInputData
from app.solver.pre_solver_validator import (
    PreSolverValidationResult,
    ValidationIssue,
    validate_scheduling_data,
)


# =============================================================================
# CONFIGURATION & EXCEPTION TYPES
# =============================================================================

VALID_MODES = {"STRICT", "DIAGNOSTIC"}
VALID_QUOTA_MODES = {"MINIMUM", "EXACT"}
VALID_PARTIAL_WEEK_POLICIES = {"PROPORTIONAL", "UNCONSTRAINED"}
VALID_HOLIDAY_ROLLOVER_POLICIES = {"COMPENSATORY_ROLLOVER", "HOLIDAY_PRECEDENCE"}


class PreSolverValidationError(ValueError):
    """Raised when pre-solver validation fails with one or more blocking errors."""

    def __init__(self, validation_result: PreSolverValidationResult):
        self.validation_result = validation_result
        codes = ", ".join(sorted(validation_result.error_codes))
        super().__init__(
            f"Pre-solver validation failed with {len(validation_result.blocking_errors)} "
            f"blocking error(s): [{codes}]"
        )


@dataclass
class ModelConfig:
    """Agreed business-rule configuration for CP-SAT model construction."""

    mode: str = "STRICT"  # 'STRICT' or 'DIAGNOSTIC'
    allow_multi_brand_per_shift: bool = True
    max_brands_per_employee_per_day: Optional[int] = None
    weekly_off_quota_mode: str = "MINIMUM"
    capacity_counts_full_shift_hours: bool = True
    trailing_partial_week_policy: str = "PROPORTIONAL"
    holiday_on_fixed_off_policy: str = "COMPENSATORY_ROLLOVER"

    def validate(self) -> None:
        """Validate ModelConfig options strictly without inventing defaults."""
        if self.mode not in VALID_MODES:
            raise ValueError(f"Unsupported mode '{self.mode}'. Expected one of {sorted(VALID_MODES)}.")
        if self.weekly_off_quota_mode not in VALID_QUOTA_MODES:
            raise ValueError(
                f"Unsupported weekly_off_quota_mode '{self.weekly_off_quota_mode}'. "
                f"Expected one of {sorted(VALID_QUOTA_MODES)}."
            )
        if self.trailing_partial_week_policy not in VALID_PARTIAL_WEEK_POLICIES:
            raise ValueError(
                f"Unsupported trailing_partial_week_policy '{self.trailing_partial_week_policy}'. "
                f"Expected one of {sorted(VALID_PARTIAL_WEEK_POLICIES)}."
            )
        if self.holiday_on_fixed_off_policy not in VALID_HOLIDAY_ROLLOVER_POLICIES:
            raise ValueError(
                f"Unsupported holiday_on_fixed_off_policy '{self.holiday_on_fixed_off_policy}'. "
                f"Expected one of {sorted(VALID_HOLIDAY_ROLLOVER_POLICIES)}."
            )
        if self.max_brands_per_employee_per_day is not None and self.max_brands_per_employee_per_day < 1:
            raise ValueError(
                f"max_brands_per_employee_per_day must be >= 1 when set; got {self.max_brands_per_employee_per_day}."
            )


# =============================================================================
# HISTORICAL BOUNDARY CONTEXT, LEDGER & REPLACEMENT-OFF STRUCTURES
# =============================================================================

@dataclass
class PendingReplacementOffObligation:
    """Month-boundary representation of an unresolved holiday replacement-off obligation."""

    employee_id: str
    holiday_date: date
    holiday_id: Optional[str] = None
    holiday_name: Optional[str] = None
    status: str = "PENDING_MANAGER_SELECTION"
    auto_approved_comp_off: bool = False
    reason: str = "PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF"
    obligation_id: Optional[int] = None
    selected_replacement_date: Optional[date] = None


@dataclass
class PriorMonthEmployeeContext:
    """Actual published prior-month boundary data for an employee (never fabricated).

    Accounting definition:
    - ``carry_forward_sevenths`` represents the previous month's normal net fractional
      weekly-off balance through month-end (excluding unresolved manager-pending
      holiday replacement obligations, which are carried separately via
      ``carried_pending_replacement_offs``).
    - Because month-end carry-forward already includes all prior-month normal accrual
      and actual weekly offs, ``boundary_week_prior_accrual_sevenths`` and
      ``boundary_week_actual_offs`` serve as informational boundary-week metadata
      and are NEVER added or subtracted a second time in the monthly ledger.
    - ``carried_pending_replacement_offs`` preserves unresolved
      ``PENDING_MANAGER_SELECTION`` obligations across months without auto-scheduling
      them in CP-SAT or marking them as approved comp-offs or taken weekly offs.
    """

    employee_id: str
    carry_forward_sevenths: int = 0
    boundary_week_prior_days: int = 0
    boundary_week_prior_accrual_sevenths: int = 0
    boundary_week_actual_offs: int = 0
    boundary_week_actual_work_minutes: int = 0
    boundary_week_prior_weekly_cap_minutes: Optional[int] = None
    has_published_history: bool = False
    carried_pending_replacement_offs: List[PendingReplacementOffObligation] = field(default_factory=list)


@dataclass
class WeeklyOffWeekBreakdown:
    """Monday-Sunday calendar week breakdown within the employee's unified entitlement ledger."""

    iso_year: int
    iso_week: int
    dates_in_month: List[date]
    accrued_sevenths: int
    prior_boundary_offs_credited: int
    required_offs_in_month: int
    available_non_absent_days: int
    fixed_off_days_count: int
    fixed_absorbed_count: int
    pending_replacement_offs_count: int = 0


@dataclass
class EmployeeWeeklyOffLedger:
    """Unified cumulative weekly-off entitlement ledger in exact integer sevenths.

    Accounting rules:
    - ``prior_carry_forward_sevenths`` carries ONLY the normal fractional balance
      from the previous month, kept separate from ``carried_pending_replacement_offs``.
    - ``fixed_absorbed_adjustment`` counts ONLY fixed weekly offs absorbed by approved
      leave/absence (or holidays under HOLIDAY_PRECEDENCE); pending rollover holidays
      are NEVER counted as satisfied or absorbed offs.
    - ``carried_pending_replacement_offs_count`` and ``current_period_pending_replacement_offs_count``
      sum into ``pending_replacement_offs_count`` (``pending_replacement_sevenths``),
      keeping unresolved rollover obligations visible across months.
    - ``post_replacement_fractional_balance_sevenths`` equals ``total_accrued_sevenths -
      7 * (remaining_required_offs + fixed_absorbed_adjustment +
      current_period_pending_replacement_offs_count)`` (normal carry-forward
      separable from pending replacement obligations).
    - ``ending_fractional_balance_sevenths`` equals
      ``post_replacement_fractional_balance_sevenths + pending_replacement_sevenths``,
      retaining unsatisfied pending replacement sevenths until manager selection.
    """

    employee_id: str
    prior_carry_forward_sevenths: int
    boundary_week_prior_accrual_sevenths: int
    current_period_accrual_sevenths: int
    total_accrued_sevenths: int
    gross_monthly_target_offs: int
    actual_offs_already_taken: int
    fixed_absorbed_adjustment: int
    remaining_required_offs: int
    ending_fractional_balance_sevenths: int
    pending_replacement_offs_count: int = 0
    pending_replacement_sevenths: int = 0
    post_replacement_fractional_balance_sevenths: int = 0
    carried_pending_replacement_offs_count: int = 0
    current_period_pending_replacement_offs_count: int = 0
    weekly_breakdown: List[WeeklyOffWeekBreakdown] = field(default_factory=list)


@dataclass
class ProposedReplacementOffRequirement:
    """Pending compensatory replacement-off request requiring manager date selection."""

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
    validation_checks_required: Tuple[str, ...] = (
        "COVERAGE",
        "EMPLOYEE_CAPACITY",
        "WEEKLY_OFF_RULES",
        "AVAILABILITY",
    )
    obligation_id: Optional[int] = None
    selected_replacement_date: Optional[date] = None


@dataclass
class BuiltRosterModel:
    """Complete constructed CP-SAT model, variable registries, ledgers, and objective expressions."""

    model: cp_model.CpModel
    data: SchedulingInputData
    config: ModelConfig
    validation_result: PreSolverValidationResult

    # Primary CP-SAT variable maps
    x: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    y: Dict[Tuple[str, date, str, str], cp_model.IntVar] = field(default_factory=dict)
    s_assign: Dict[Tuple[str, date, str], cp_model.IntVar] = field(default_factory=dict)
    is_off: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    is_holiday: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    is_unscheduled: Dict[Tuple[str, date], cp_model.IntVar] = field(default_factory=dict)
    shortage_hc: Dict[Tuple[str, str, date], cp_model.IntVar] = field(default_factory=dict)
    brand_active: Dict[Tuple[str, date, str], cp_model.IntVar] = field(default_factory=dict)

    # Structured accounting outputs (never persisted or solved here)
    weekly_off_ledgers: Dict[str, EmployeeWeeklyOffLedger] = field(default_factory=dict)
    replacement_off_requirements: List[ProposedReplacementOffRequirement] = field(default_factory=list)
    weekly_capacity_limits_minutes: Dict[Tuple[str, int, int], int] = field(default_factory=dict)
    historical_capacity_warnings: List[ValidationIssue] = field(default_factory=list)

    # Objective expression components exposed for Step 5 sequential lexicographic stages
    stage0_shortage_terms: List[cp_model.IntVar] = field(default_factory=list)
    stage1_shift_terms: List[cp_model.IntVar] = field(default_factory=list)
    stage2_backup_terms: List[cp_model.IntVar] = field(default_factory=list)
    stage2_temporary_terms: List[cp_model.IntVar] = field(default_factory=list)
    stage3_allocation_terms: List[cp_model.IntVar] = field(default_factory=list)
    employee_shift_totals: Dict[str, cp_model.LinearExpr] = field(default_factory=dict)


# =============================================================================
# INTERNAL HELPERS
# =============================================================================

def _group_dates_by_iso_week(dates: List[date]) -> List[Tuple[int, int, List[date]]]:
    """Partition ordered dates into Monday-Sunday calendar weeks preserving chronological order."""
    return group_dates_by_iso_week(dates)


def _get_effective_brand_cap(config: ModelConfig) -> Optional[int]:
    """Return effective daily distinct-brand cap, or None when unconstrained."""
    if not config.allow_multi_brand_per_shift:
        if config.max_brands_per_employee_per_day is not None:
            return min(1, config.max_brands_per_employee_per_day)
        return 1
    return config.max_brands_per_employee_per_day


def _create_decision_variables(built: BuiltRosterModel) -> None:
    """Instantiate H1-H12 CP-SAT decision variables cleanly across employees, shifts, and processes."""
    model = built.model
    data = built.data
    shift_ids = sorted(data.shifts.keys())
    emp_ids = sorted(data.employees.keys())

    for emp_id in emp_ids:
        for d in data.dates:
            tag = f"{emp_id}_{d.isoformat()}"
            x_var = model.NewBoolVar(f"x_{tag}")
            off_var = model.NewBoolVar(f"is_off_{tag}")
            hol_var = model.NewBoolVar(f"is_holiday_{tag}")
            unsch_var = model.NewBoolVar(f"is_unscheduled_{tag}")

            built.x[(emp_id, d)] = x_var
            built.is_off[(emp_id, d)] = off_var
            built.is_holiday[(emp_id, d)] = hol_var
            built.is_unscheduled[(emp_id, d)] = unsch_var
            built.stage1_shift_terms.append(x_var)

            for s_id in shift_ids:
                built.s_assign[(emp_id, d, s_id)] = model.NewBoolVar(f"s_{tag}_{s_id}")

            eligible_bps = sorted(data.daily_eligibility.get((emp_id, d), set()))
            for brand_id, process_id in eligible_bps:
                y_var = model.NewBoolVar(f"y_{tag}_{brand_id}_{process_id}")
                built.y[(emp_id, d, brand_id, process_id)] = y_var
                built.stage3_allocation_terms.append(y_var)
                role_type = data.get_assignment_type(emp_id, d, brand_id, process_id)
                if role_type == "BACKUP":
                    built.stage2_backup_terms.append(y_var)
                elif role_type == "TEMPORARY":
                    built.stage2_temporary_terms.append(y_var)

        built.employee_shift_totals[emp_id] = cp_model.LinearExpr.Sum(
            [built.x[(emp_id, d)] for d in data.dates]
        )

    if built.config.mode == "DIAGNOSTIC":
        for d in data.dates:
            for brand_id, process_id in sorted(data.operating_processes.get(d, set())):
                min_staff = data.daily_coverage[(brand_id, process_id, d)][0]
                sh_var = model.NewIntVar(
                    0,
                    max(0, min_staff),
                    f"shortage_{brand_id}_{process_id}_{d.isoformat()}",
                )
                built.shortage_hc[(brand_id, process_id, d)] = sh_var
                built.stage0_shortage_terms.append(sh_var)


def _apply_h1_h10_status_and_holiday_bounds(built: BuiltRosterModel) -> None:
    """Enforce H1 normalized daily status partition and H10 public holiday bounds."""
    model = built.model
    data = built.data
    for emp_id in sorted(data.employees.keys()):
        for d in data.dates:
            x_var = built.x[(emp_id, d)]
            off_var = built.is_off[(emp_id, d)]
            hol_var = built.is_holiday[(emp_id, d)]
            unsch_var = built.is_unscheduled[(emp_id, d)]

            # H10: Never assign HOLIDAY on ordinary non-holiday dates
            if not data.is_public_holiday(d):
                model.Add(hol_var == 0)

            # H1: Partition of unity (Absence=1 forces all status decision variables to 0)
            if data.get_absence(emp_id, d) is not None:
                model.Add(x_var == 0)
                model.Add(off_var == 0)
                model.Add(hol_var == 0)
                model.Add(unsch_var == 0)
            else:
                model.Add(x_var + off_var + hol_var + unsch_var == 1)


def _apply_h2_h3_h4_h5_h11_work_packing_and_daily_capacity(built: BuiltRosterModel) -> None:
    """Enforce H2 work-process-shift linking, bidirectional brand limits, H3/H4 packing, H5 daily cap, and H11 closures."""
    model = built.model
    data = built.data
    shift_ids = sorted(data.shifts.keys())
    effective_brand_cap = _get_effective_brand_cap(built.config)

    for emp_id in sorted(data.employees.keys()):
        for d in data.dates:
            x_var = built.x[(emp_id, d)]
            shift_vars = [built.s_assign[(emp_id, d, s_id)] for s_id in shift_ids]

            # H2: Exactly one shift template assigned iff working
            model.Add(sum(shift_vars) == x_var)

            eligible_bps = sorted(data.daily_eligibility.get((emp_id, d), set()))
            y_vars_day: List[cp_model.IntVar] = []
            y_by_brand: Dict[str, List[cp_model.IntVar]] = {}
            workload_terms: List[cp_model.LinearExpr] = []

            for brand_id, process_id in eligible_bps:
                y_var = built.y[(emp_id, d, brand_id, process_id)]
                y_vars_day.append(y_var)
                y_by_brand.setdefault(brand_id, []).append(y_var)

                # H11: Closed processes cannot receive allocations
                if not data.is_operating(brand_id, process_id, d):
                    model.Add(y_var == 0)
                else:
                    # H2: Work <-> process linking
                    model.Add(y_var <= x_var)
                    req_hours = data.daily_coverage[(brand_id, process_id, d)][2]
                    proc_mins = int(round(req_hours * 60))
                    workload_terms.append(y_var * proc_mins)

            # H2: Working day requires >= 1 active process allocation
            if y_vars_day:
                model.Add(x_var <= sum(y_vars_day))
            else:
                model.Add(x_var == 0)

            # Safeguard 1: Bidirectional brand_active linking (y -> brand_active and brand_active -> sum(y))
            if effective_brand_cap is not None and y_by_brand:
                brand_vars: List[cp_model.IntVar] = []
                for brand_id in sorted(y_by_brand.keys()):
                    b_y_vars = y_by_brand[brand_id]
                    b_var = model.NewBoolVar(f"brand_active_{emp_id}_{d.isoformat()}_{brand_id}")
                    built.brand_active[(emp_id, d, brand_id)] = b_var
                    brand_vars.append(b_var)
                    for y_var in b_y_vars:
                        model.Add(y_var <= b_var)
                    model.Add(b_var <= sum(b_y_vars))
                model.Add(sum(brand_vars) <= effective_brand_cap)

            shift_net_min_expr = cp_model.LinearExpr.Sum(
                [built.s_assign[(emp_id, d, s_id)] * data.shifts[s_id].net_work_minutes for s_id in shift_ids]
            )
            workload_min_expr = (
                cp_model.LinearExpr.Sum(workload_terms) if workload_terms else 0
            )

            # H3 & H4: Allocation workload minutes must fit inside assigned shift net minutes (buffer_min >= 0)
            model.Add(workload_min_expr <= shift_net_min_expr)

            # H5: Effective-dated daily capacity (separate full-shift vs active-workload accounting)
            cap_d = data.get_capacity(emp_id, d)
            if cap_d is not None:
                cap_daily_mins = int(round(cap_d.max_hours_per_day * 60))
                if built.config.capacity_counts_full_shift_hours:
                    model.Add(shift_net_min_expr <= cap_daily_mins)
                else:
                    model.Add(workload_min_expr <= cap_daily_mins)


def _compute_day_work_minutes_expr(
    built: BuiltRosterModel,
    emp_id: str,
    d: date,
) -> cp_model.LinearExpr:
    """Return daily capacity consumption expression (full net shift minutes or active workload)."""
    data = built.data
    if built.config.capacity_counts_full_shift_hours:
        return cp_model.LinearExpr.Sum(
            [
                built.s_assign[(emp_id, d, s_id)] * data.shifts[s_id].net_work_minutes
                for s_id in sorted(data.shifts.keys())
            ]
        )

    terms = []
    for brand_id, process_id in sorted(data.daily_eligibility.get((emp_id, d), set())):
        if data.is_operating(brand_id, process_id, d):
            req_hours = data.daily_coverage[(brand_id, process_id, d)][2]
            proc_mins = int(round(req_hours * 60))
            terms.append(built.y[(emp_id, d, brand_id, process_id)] * proc_mins)
    return cp_model.LinearExpr.Sum(terms) if terms else cp_model.LinearExpr.Sum([])


def _apply_h6_prorated_weekly_capacity(
    built: BuiltRosterModel,
    weeks: List[Tuple[int, int, List[date]]],
    prior_context: Dict[str, PriorMonthEmployeeContext],
) -> None:
    """Enforce H6 weekly, partial-week, and boundary-week capacity via shared capacity_utils."""
    model = built.model
    data = built.data

    for emp_id in sorted(data.employees.keys()):
        ctx = prior_context.get(emp_id)

        def _resolve_weekly_cap_mins(d: date, _eid: str = emp_id) -> Optional[int]:
            cap_d = data.get_capacity(_eid, d)
            if cap_d is None:
                return None
            return int(round(cap_d.max_hours_per_week * 60))

        for idx, (iso_year, iso_week, week_dates) in enumerate(weeks):
            has_history = ctx is not None and ctx.has_published_history
            prior_days = ctx.boundary_week_prior_days if ctx is not None else 0
            prior_cap_mins = ctx.boundary_week_prior_weekly_cap_minutes if ctx is not None else None

            weekly_cap_mins, uses_verified_history = compute_weekly_capacity_limit_minutes(
                week_dates,
                is_first_week=(idx == 0),
                has_published_history=has_history,
                boundary_week_prior_days=prior_days,
                boundary_week_prior_weekly_cap_minutes=prior_cap_mins,
                resolve_daily_weekly_cap_minutes=_resolve_weekly_cap_mins,
            )
            built.weekly_capacity_limits_minutes[(emp_id, iso_year, iso_week)] = weekly_cap_mins
            month_week_work_expr = cp_model.LinearExpr.Sum(
                [_compute_day_work_minutes_expr(built, emp_id, d) for d in week_dates]
            )

            if uses_verified_history and ctx is not None:
                model.Add(ctx.boundary_week_actual_work_minutes + month_week_work_expr <= weekly_cap_mins)
            else:
                if (
                    idx == 0
                    and ctx is not None
                    and ctx.has_published_history
                    and ctx.boundary_week_prior_days > 0
                    and ctx.boundary_week_prior_weekly_cap_minutes is None
                ):
                    built.historical_capacity_warnings.append(
                        ValidationIssue(
                            code="HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED",
                            severity="WARNING",
                            category="HISTORICAL",
                            message=(
                                f"Employee {emp_id} has published prior-month history covering "
                                f"{ctx.boundary_week_prior_days} boundary-week day(s) before {week_dates[0]}, "
                                "but previous-month weekly capacity could not be verified. Current-month capacity "
                                "was not assumed for prior days; boundary-week capacity evaluated over known "
                                "current-month dates only."
                            ),
                            is_blocking=False,
                            employee_id=emp_id,
                            conflict_date=week_dates[0],
                            details={
                                "iso_year": iso_year,
                                "iso_week": iso_week,
                                "boundary_week_prior_days": ctx.boundary_week_prior_days,
                            },
                        )
                    )
                model.Add(month_week_work_expr <= weekly_cap_mins)


def _build_replacement_off_candidates(
    data: SchedulingInputData,
    emp_id: str,
    holiday_date: date,
) -> List[date]:
    """Identify non-absent, non-holiday, non-fixed-off dates >= holiday_date in the same month."""
    candidates: List[date] = []
    for d in data.dates:
        if d < holiday_date:
            continue
        if data.get_absence(emp_id, d) is not None or data.is_public_holiday(d):
            continue
        pol_d = data.get_weekly_off_policy(emp_id, d)
        if pol_d is not None and pol_d.policy_type == "FIXED" and d.weekday() in set(pol_d.fixed_weekdays):
            continue
        candidates.append(d)
    return candidates


def _apply_h7_h8_weekly_off_ledger_and_fixed_rules(
    built: BuiltRosterModel,
    weeks: List[Tuple[int, int, List[date]]],
    prior_context: Dict[str, PriorMonthEmployeeContext],
) -> None:
    """Enforce H8 fixed weekly-off rules, pending holiday rollover, and H7 unified cumulative ledger."""
    model = built.model
    data = built.data
    config = built.config

    for emp_id in sorted(data.employees.keys()):
        # 1. H8: Enforce FIXED policy date rules and build pending rollover requirements
        fixed_absorbed_dates: Set[date] = set()
        fixed_holiday_pending_dates: Set[date] = set()
        fixed_off_dates: Set[date] = set()

        for d in data.dates:
            pol_d = data.get_weekly_off_policy(emp_id, d)
            if pol_d is None:
                continue

            off_var = built.is_off[(emp_id, d)]
            hol_var = built.is_holiday[(emp_id, d)]
            x_var = built.x[(emp_id, d)]
            unsch_var = built.is_unscheduled[(emp_id, d)]

            if pol_d.policy_type == "FIXED":
                if d.weekday() in set(pol_d.fixed_weekdays):
                    fixed_off_dates.add(d)
                    model.Add(x_var == 0)
                    model.Add(unsch_var == 0)

                    if data.get_absence(emp_id, d) is not None:
                        # Absence absorbs fixed weekly off; no automatic extra off or replacement granted
                        model.Add(off_var == 0)
                        model.Add(hol_var == 0)
                        fixed_absorbed_dates.add(d)
                    elif data.is_public_holiday(d):
                        model.Add(hol_var == 1)
                        model.Add(off_var == 0)

                        # Correction 3 & Safeguard 4: Under COMPENSATORY_ROLLOVER, keep obligation pending
                        # (neither absorbed as leave nor auto-scheduled in CP-SAT).
                        if config.holiday_on_fixed_off_policy == "COMPENSATORY_ROLLOVER":
                            fixed_holiday_pending_dates.add(d)
                            hol = data.public_holidays[d]
                            candidates = _build_replacement_off_candidates(data, emp_id, d)
                            built.replacement_off_requirements.append(
                                ProposedReplacementOffRequirement(
                                    employee_id=emp_id,
                                    holiday_date=d,
                                    holiday_id=hol.holiday_id,
                                    holiday_name=hol.holiday_name,
                                    eligible_candidate_dates=candidates,
                                    requires_carry_forward_review=(len(candidates) == 0),
                                )
                            )
                        else:
                            fixed_absorbed_dates.add(d)
                    else:
                        model.Add(off_var == 1)
                        model.Add(hol_var == 0)
                else:
                    # Non-fixed weekdays under FIXED policy must not silently receive WEEKLY_OFF
                    model.Add(off_var == 0)

        # Carry forward any unresolved prior-month pending replacement obligations explicitly
        # (never discard, never auto-schedule in CP-SAT, never convert to approved comp_off).
        ctx = prior_context.get(emp_id)
        carried_pending_count = 0
        if ctx is not None:
            for obligation in ctx.carried_pending_replacement_offs:
                if obligation.employee_id != emp_id:
                    raise ValueError(
                        f"PriorMonthEmployeeContext for '{emp_id}' contains obligation for '{obligation.employee_id}'."
                    )
                if obligation.status == "PENDING_MANAGER_SELECTION":
                    carried_pending_count += 1
                    candidates = _build_replacement_off_candidates(data, emp_id, obligation.holiday_date)
                    built.replacement_off_requirements.append(
                        ProposedReplacementOffRequirement(
                            employee_id=emp_id,
                            holiday_date=obligation.holiday_date,
                            holiday_id=obligation.holiday_id,
                            holiday_name=obligation.holiday_name,
                            status="PENDING_MANAGER_SELECTION",
                            auto_approved_comp_off=False,
                            is_carried_over=True,
                            eligible_candidate_dates=candidates,
                            requires_carry_forward_review=(len(candidates) == 0),
                            reason=obligation.reason,
                            obligation_id=obligation.obligation_id,
                            selected_replacement_date=obligation.selected_replacement_date,
                        )
                    )

        # 2. H7: Unified Cumulative Entitlement Ledger (Safeguard 3: single accounting path, no double counting)
        # Note: prior_cf_7 represents ONLY normal net fractional carry-forward through M-1 month-end,
        # kept strictly separate from carried_pending_count.
        prior_cf_7 = ctx.carry_forward_sevenths if ctx is not None else 0
        prior_boundary_accrual_7 = (
            ctx.boundary_week_prior_accrual_sevenths
            if (ctx is not None and ctx.has_published_history)
            else 0
        )
        prior_boundary_actual_offs = (
            ctx.boundary_week_actual_offs
            if (ctx is not None and ctx.has_published_history)
            else 0
        )

        running_gross_7 = prior_cf_7
        prev_cum_offs = 0
        current_period_accrual_7 = 0
        total_fixed_absorbed = 0
        current_pending_replacements = 0
        weekly_breakdowns: List[WeeklyOffWeekBreakdown] = []

        for idx, (iso_year, iso_week, week_dates) in enumerate(weeks):
            week_accrual_7 = 0
            week_non_absent_flexible_days = 0
            week_fixed_count = 0
            week_fixed_absorbed = 0
            week_pending_replacements = 0
            has_flexible_in_week = False

            for d in week_dates:
                pol_d = data.get_weekly_off_policy(emp_id, d)
                if pol_d is None:
                    continue
                week_accrual_7 += pol_d.offs_per_week
                if d in fixed_off_dates:
                    week_fixed_count += 1
                    if d in fixed_absorbed_dates:
                        week_fixed_absorbed += 1
                    elif d in fixed_holiday_pending_dates:
                        week_pending_replacements += 1
                elif pol_d.policy_type == "FLEXIBLE":
                    has_flexible_in_week = True
                    if data.get_absence(emp_id, d) is None:
                        week_non_absent_flexible_days += 1

            current_period_accrual_7 += week_accrual_7
            total_fixed_absorbed += week_fixed_absorbed
            current_pending_replacements += week_pending_replacements

            is_complete_week = (
                len(week_dates) == 7
                or (idx == 0 and ctx is not None and ctx.has_published_history and ctx.boundary_week_prior_days + len(week_dates) == 7)
            )
            running_gross_7 += week_accrual_7
            cum_offs_at_week = max(0, running_gross_7 // 7)
            week_gross_delta = max(0, cum_offs_at_week - prev_cum_offs)
            prev_cum_offs = cum_offs_at_week

            # Prior boundary offs are already reflected inside prior_cf_7; expose on W_1 breakdown for auditability only.
            prior_credited_this_week = prior_boundary_actual_offs if idx == 0 else 0

            # Days where FIXED weekly off was overridden by H8 (either absorbed by leave or converted to HOLIDAY pending manager rollover)
            week_fixed_non_auto_off = week_fixed_absorbed + week_pending_replacements
            unpreempted_fixed = max(0, week_fixed_count - week_fixed_non_auto_off)
            if not has_flexible_in_week:
                # Pure FIXED week: H8 strictly determines automatic is_off on unpreempted fixed weekdays without shifting
                week_required = unpreempted_fixed
            elif config.trailing_partial_week_policy == "UNCONSTRAINED" and not is_complete_week:
                week_required = unpreempted_fixed
                prev_cum_offs -= week_gross_delta
            else:
                max_achievable = unpreempted_fixed + week_non_absent_flexible_days
                week_after_preempted = max(0, week_gross_delta - week_fixed_non_auto_off)
                week_required = max(unpreempted_fixed, min(week_after_preempted, max_achievable))

            week_off_expr = cp_model.LinearExpr.Sum([built.is_off[(emp_id, d)] for d in week_dates])
            if config.weekly_off_quota_mode == "EXACT":
                model.Add(week_off_expr == week_required)
            else:
                model.Add(week_off_expr >= week_required)

            weekly_breakdowns.append(
                WeeklyOffWeekBreakdown(
                    iso_year=iso_year,
                    iso_week=iso_week,
                    dates_in_month=list(week_dates),
                    accrued_sevenths=week_accrual_7,
                    prior_boundary_offs_credited=prior_credited_this_week,
                    required_offs_in_month=week_required,
                    available_non_absent_days=week_non_absent_flexible_days + unpreempted_fixed if (
                        config.trailing_partial_week_policy != "UNCONSTRAINED" or is_complete_week
                    ) else len(week_dates),
                    fixed_off_days_count=week_fixed_count,
                    fixed_absorbed_count=week_fixed_absorbed,
                    pending_replacement_offs_count=week_pending_replacements,
                )
            )

        total_accrued_7 = prior_cf_7 + current_period_accrual_7
        gross_monthly_target = max(0, total_accrued_7 // 7)
        remaining_required = sum(wb.required_offs_in_month for wb in weekly_breakdowns)

        # Monthly minimum floor derived directly from the same ledger (consistent, no double counting)
        if config.weekly_off_quota_mode == "EXACT":
            model.Add(cp_model.LinearExpr.Sum([built.is_off[(emp_id, d)] for d in data.dates]) == remaining_required)
        else:
            model.Add(cp_model.LinearExpr.Sum([built.is_off[(emp_id, d)] for d in data.dates]) >= remaining_required)

        # Pending holiday replacements (carried from M-1 + incurred in M) are NOT counted as satisfied
        # or leave-absorbed; current-month accrual already includes current_pending_replacements so subtract
        # 7*current_pending_replacements to isolate pure normal fractional CF, while carried obligations sit
        # separately in total_pending_replacements / pending_replacement_7.
        total_pending_replacements = carried_pending_count + current_pending_replacements
        pending_replacement_7 = 7 * total_pending_replacements
        post_replacement_balance_7 = (
            total_accrued_7
            - 7 * (remaining_required + total_fixed_absorbed)
            - 7 * current_pending_replacements
        )
        ending_balance_7 = post_replacement_balance_7 + pending_replacement_7

        built.weekly_off_ledgers[emp_id] = EmployeeWeeklyOffLedger(
            employee_id=emp_id,
            prior_carry_forward_sevenths=prior_cf_7,
            boundary_week_prior_accrual_sevenths=prior_boundary_accrual_7,
            current_period_accrual_sevenths=current_period_accrual_7,
            total_accrued_sevenths=total_accrued_7,
            gross_monthly_target_offs=gross_monthly_target,
            actual_offs_already_taken=prior_boundary_actual_offs,
            fixed_absorbed_adjustment=total_fixed_absorbed,
            remaining_required_offs=remaining_required,
            ending_fractional_balance_sevenths=ending_balance_7,
            pending_replacement_offs_count=total_pending_replacements,
            pending_replacement_sevenths=pending_replacement_7,
            post_replacement_fractional_balance_sevenths=post_replacement_balance_7,
            carried_pending_replacement_offs_count=carried_pending_count,
            current_period_pending_replacement_offs_count=current_pending_replacements,
            weekly_breakdown=weekly_breakdowns,
        )


def _apply_h9_shift_rest_constraints(built: BuiltRosterModel) -> None:
    """Enforce H9 dynamic rest threshold within month and from published Day 0 shifts only."""
    model = built.model
    data = built.data
    shift_ids = sorted(data.shifts.keys())
    ordered_dates = sorted(data.dates)

    for emp_id in sorted(data.employees.keys()):
        # Day 0 -> Day 1 boundary (applied ONLY when verified published Day 0 shift exists)
        if ordered_dates and emp_id in data.day_0_shifts:
            day_1 = ordered_dates[0]
            hist_s0 = data.day_0_shifts[emp_id]
            cap_day_1 = data.get_capacity(emp_id, day_1)
            if cap_day_1 is not None:
                min_rest_mins = int(round(cap_day_1.min_rest_hours_between_shifts * 60))
                for s2_id in shift_ids:
                    rest_mins = int(round(data.get_rest_hours(hist_s0.shift_id, s2_id) * 60))
                    if rest_mins < min_rest_mins:
                        model.Add(built.s_assign[(emp_id, day_1, s2_id)] == 0)

        # Within-month consecutive transitions (d_prev -> d_curr)
        for i in range(1, len(ordered_dates)):
            d_prev = ordered_dates[i - 1]
            d_curr = ordered_dates[i]
            cap_curr = data.get_capacity(emp_id, d_curr)
            if cap_curr is None:
                continue
            min_rest_mins = int(round(cap_curr.min_rest_hours_between_shifts * 60))
            for s1_id in shift_ids:
                for s2_id in shift_ids:
                    rest_mins = int(round(data.get_rest_hours(s1_id, s2_id) * 60))
                    if rest_mins < min_rest_mins:
                        model.Add(
                            built.s_assign[(emp_id, d_prev, s1_id)]
                            + built.s_assign[(emp_id, d_curr, s2_id)]
                            <= 1
                        )


def _apply_h12_coverage_requirements(built: BuiltRosterModel) -> None:
    """Enforce H12 minimum and maximum staffing coverage per operating process and date."""
    model = built.model
    data = built.data
    emp_ids = sorted(data.employees.keys())

    for d in data.dates:
        for brand_id, process_id in sorted(data.operating_processes.get(d, set())):
            min_staff, max_staff, _ = data.daily_coverage[(brand_id, process_id, d)]
            assigned_y_vars = [
                built.y[(emp_id, d, brand_id, process_id)]
                for emp_id in emp_ids
                if (emp_id, d, brand_id, process_id) in built.y
            ]
            total_staff_expr = cp_model.LinearExpr.Sum(assigned_y_vars) if assigned_y_vars else 0

            if built.config.mode == "STRICT":
                model.Add(total_staff_expr >= min_staff)
            else:
                sh_var = built.shortage_hc[(brand_id, process_id, d)]
                model.Add(total_staff_expr + sh_var >= min_staff)

            if max_staff is not None:
                model.Add(total_staff_expr <= max_staff)


# =============================================================================
# PUBLIC MODEL BUILDER ENTRY POINT
# =============================================================================

def build_roster_model(
    data: SchedulingInputData,
    config: Optional[ModelConfig] = None,
    validation_result: Optional[PreSolverValidationResult] = None,
    prior_month_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
) -> BuiltRosterModel:
    """
    Build a complete Google OR-Tools CP-SAT CpModel from validated scheduling inputs.

    Does NOT run CpSolver or mutate database state. Raises PreSolverValidationError
    if blocking pre-solver validation issues exist.
    """
    resolved_config = config or ModelConfig()
    resolved_config.validate()

    # Always validate the exact current scheduling data so stale or mismatched
    # PreSolverValidationResult instances can never bypass pre-solver blocking checks.
    resolved_validation = validate_scheduling_data(data)
    if not resolved_validation.is_valid:
        raise PreSolverValidationError(resolved_validation)

    built = BuiltRosterModel(
        model=cp_model.CpModel(),
        data=data,
        config=resolved_config,
        validation_result=resolved_validation,
    )

    weeks = _group_dates_by_iso_week(data.dates)
    resolved_prior = prior_month_context or {}

    _create_decision_variables(built)
    _apply_h1_h10_status_and_holiday_bounds(built)
    _apply_h2_h3_h4_h5_h11_work_packing_and_daily_capacity(built)
    _apply_h6_prorated_weekly_capacity(built, weeks, resolved_prior)
    _apply_h7_h8_weekly_off_ledger_and_fixed_rules(built, weeks, resolved_prior)
    _apply_h9_shift_rest_constraints(built)
    _apply_h12_coverage_requirements(built)

    return built
