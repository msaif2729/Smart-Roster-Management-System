"""V2 Data Loader for the Simplified DataStraw Roster Solver (Step 1).

Loads and normalizes scheduling inputs from PostgreSQL into structured
``V2SchedulingInputData`` dataclasses while keeping V1 (``app.solver``) untouched:
- Supports any positive count of active employees (no hardcoded 30-employee cap).
- Resolves ``scheduling_defaults`` singleton and explicit ``weekly_off_policies``
  override precedence (explicit employee policy overrides defaults; missing
  employee policy inherits ``scheduling_defaults``).
- Resolves optional ``max_offs_per_week`` with explicit ``is not None`` checks.
- Loads active ``employee_qualifications`` and enforces both active assignment
  and active process qualification before admitting daily eligibility.
- Loads simple ``PREFERRED_OFF`` weekly-off preferences (weekday / specific_date)
  and expands target month dates cleanly without preference-group ranking.
- Applies strict absence precedence (LEAVE > COMP_OFF > UNAVAILABLE; APPROVED only)
  and zero fabrication of missing prior-month roster history.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, time, timedelta
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.models.master import (
    Brand,
    Employee,
    EmployeeAssignment,
    EmployeeQualification,
    Pod,
    Process,
)
from app.models.roster import RosterRun
from app.models.scheduling import (
    CompOff,
    CoverageRequirement,
    EmployeeAvailability,
    EmployeeCapacity,
    EmployeePreference,
    LeaveRequest,
    ProcessWorkingRule,
    PublicHoliday,
    SchedulingDefault,
    Shift,
    WeeklyOffPolicy,
)


# =============================================================================
# DATA STRUCTURES FOR V2 SCHEDULING INPUTS
# =============================================================================

@dataclass
class EmployeeData:
    employee_id: str
    employee_code: str
    full_name: str
    email: str
    pod_id: Optional[str]
    daily_capacity_hours: float
    weekly_capacity_hours: float


@dataclass
class PodData:
    pod_id: str
    pod_code: str
    pod_name: str
    lead_employee_id: Optional[str]


@dataclass
class BrandData:
    brand_id: str
    brand_code: str
    brand_name: str
    staffing_type: str
    region_code: str
    timezone: str
    active: bool


@dataclass
class ProcessData:
    process_id: str
    process_code: str
    process_name: str
    default_daily_hours: float
    active: bool


@dataclass
class ShiftData:
    shift_id: str
    shift_code: str
    shift_name: str
    start_time: time
    end_time: time
    break_minutes: int
    gross_duration_minutes: int
    net_work_minutes: int
    net_work_hours: float
    is_active: bool


@dataclass
class CapacityData:
    capacity_id: Optional[str]
    employee_id: str
    max_hours_per_day: float
    max_hours_per_week: float
    min_rest_hours_between_shifts: float
    effective_from: Optional[date]
    effective_to: Optional[date]
    is_fallback: bool = False


@dataclass
class SchedulingDefaultsData:
    default_min_offs_per_week: int = 1
    default_max_offs_per_week: int = 2
    default_weekly_off_policy_type: str = "FLEXIBLE"
    is_from_database: bool = True


@dataclass
class WeeklyOffPolicyData:
    policy_id: Optional[str]
    employee_id: str
    offs_per_week: int
    max_offs_per_week: Optional[int]
    policy_type: str  # 'FIXED' or 'FLEXIBLE'
    fixed_weekdays: List[int] = field(default_factory=list)  # 0=Mon ... 6=Sun
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_configured: bool = True
    source: str = "EXPLICIT_POLICY"  # 'EXPLICIT_POLICY' or 'SCHEDULING_DEFAULTS'

    @property
    def effective_max_offs_per_week(self) -> int:
        """Return max_offs_per_week using explicit None check (preserves 0)."""
        if self.max_offs_per_week is not None:
            return self.max_offs_per_week
        return self.offs_per_week


@dataclass
class AssignmentData:
    assignment_id: str
    employee_id: str
    brand_id: str
    process_id: str
    assignment_type: str  # 'PRIMARY', 'BACKUP', 'TEMPORARY'
    is_backup: bool
    is_primary: bool
    priority: int
    valid_from: date
    valid_to: Optional[date]
    is_active: bool


@dataclass
class WorkingRuleData:
    working_rule_id: str
    brand_id: str
    process_id: str
    weekdays: Dict[int, bool]  # 0=Mon .. 6=Sun
    public_holiday_policy: str  # 'WORK' or 'CLOSED'
    effective_from: date
    effective_to: Optional[date]


@dataclass
class CoverageRequirementData:
    coverage_requirement_id: str
    brand_id: str
    process_id: str
    minimum_staff: int
    maximum_staff: Optional[int]
    required_hours_per_employee: float
    required_minutes_per_employee: int
    effective_from: date
    effective_to: Optional[date]


@dataclass
class PublicHolidayData:
    holiday_id: str
    holiday_name: str
    holiday_date: date
    region_code: str


@dataclass
class AbsenceRecord:
    employee_id: str
    work_date: date
    absence_type: str  # 'LEAVE', 'COMP_OFF', 'UNAVAILABLE'
    source_id: str
    source_table: str
    details: Optional[str] = None
    overlapping_source_ids: List[str] = field(default_factory=list)


@dataclass
class WeeklyOffPreferenceData:
    """Simple weekly-off soft preference (`PREFERRED_OFF` by weekday or specific_date)."""

    preference_id: str
    employee_id: str
    preference_type: str  # Always 'PREFERRED_OFF' for solver_v2 soft weekly-off terms
    weekday: Optional[int]
    specific_date: Optional[date]
    weight: int
    target_dates: List[date] = field(default_factory=list)


@dataclass
class DataLoaderWarning:
    code: str
    severity: str  # 'INFO', 'WARNING', 'ERROR'
    message: str
    employee_id: Optional[str] = None
    conflict_date: Optional[date] = None
    brand_id: Optional[str] = None
    process_id: Optional[str] = None


@dataclass
class HistoricalShiftData:
    employee_id: str
    work_date: date
    shift_id: str
    shift_end_time: time
    status: str


# =============================================================================
# SCHEDULING INPUT CONTAINER
# =============================================================================

@dataclass
class V2SchedulingInputData:
    """Normalized container holding all scheduling inputs for the V2 CP-SAT pipeline."""

    year: int
    month: int
    start_date: date
    end_date: date
    dates: List[date]
    region_code: str = "IN-MH"

    scheduling_defaults: SchedulingDefaultsData = field(default_factory=SchedulingDefaultsData)
    employees: Dict[str, EmployeeData] = field(default_factory=dict)
    pods: Dict[str, PodData] = field(default_factory=dict)
    brands: Dict[str, BrandData] = field(default_factory=dict)
    processes: Dict[str, ProcessData] = field(default_factory=dict)
    shifts: Dict[str, ShiftData] = field(default_factory=dict)

    capacities: Dict[str, CapacityData] = field(default_factory=dict)
    capacity_records: Dict[str, List[CapacityData]] = field(default_factory=dict)

    weekly_off_policies: Dict[str, WeeklyOffPolicyData] = field(default_factory=dict)
    weekly_off_policy_records: Dict[str, List[WeeklyOffPolicyData]] = field(default_factory=dict)
    unresolved_policy_employees: Set[str] = field(default_factory=set)

    employee_qualifications: Dict[str, Set[str]] = field(default_factory=dict)
    assignments: List[AssignmentData] = field(default_factory=list)
    invalid_assignments: List[AssignmentData] = field(default_factory=list)
    unqualified_assignments: List[AssignmentData] = field(default_factory=list)

    working_rules: Dict[Tuple[str, str], List[WorkingRuleData]] = field(default_factory=dict)
    coverage_requirements: Dict[Tuple[str, str], List[CoverageRequirementData]] = field(default_factory=dict)
    public_holidays: Dict[date, PublicHolidayData] = field(default_factory=dict)
    absences: Dict[Tuple[str, date], AbsenceRecord] = field(default_factory=dict)
    weekly_off_preferences: List[WeeklyOffPreferenceData] = field(default_factory=list)
    ignored_preference_ids: List[str] = field(default_factory=list)

    day_0_shifts: Dict[str, HistoricalShiftData] = field(default_factory=dict)
    published_prior_run_id: Optional[int] = None
    prior_month: Optional[date] = None
    missing_day_0_employees: List[str] = field(default_factory=list)
    warnings: List[DataLoaderWarning] = field(default_factory=list)

    # Pre-computed daily lookups
    eligible_brand_processes: Dict[str, Set[Tuple[str, str]]] = field(default_factory=dict)
    daily_eligibility: Dict[Tuple[str, date], Set[Tuple[str, str]]] = field(default_factory=dict)
    daily_assignment_type: Dict[Tuple[str, date, str, str], str] = field(default_factory=dict)
    daily_capacity: Dict[Tuple[str, date], CapacityData] = field(default_factory=dict)
    daily_weekly_off_policy: Dict[Tuple[str, date], WeeklyOffPolicyData] = field(default_factory=dict)
    operating_processes: Dict[date, Set[Tuple[str, str]]] = field(default_factory=dict)
    daily_coverage: Dict[Tuple[str, str, date], Tuple[int, Optional[int], float]] = field(default_factory=dict)
    rest_matrix: Dict[Tuple[str, str], float] = field(default_factory=dict)

    def is_operating(self, brand_id: str, process_id: str, d: date) -> bool:
        return (brand_id, process_id) in self.operating_processes.get(d, set())

    def is_public_holiday(self, d: date) -> bool:
        return d in self.public_holidays

    def get_absence(self, employee_id: str, d: date) -> Optional[AbsenceRecord]:
        return self.absences.get((employee_id, d))

    def is_qualified(self, employee_id: str, process_id: str) -> bool:
        return process_id in self.employee_qualifications.get(employee_id, set())

    def get_assignment_type(
        self,
        employee_id: str,
        d: date,
        brand_id: str,
        process_id: str,
    ) -> str:
        key = (employee_id, d, brand_id, process_id)
        if key in self.daily_assignment_type:
            return self.daily_assignment_type[key]
        return "PRIMARY"

    def get_assignment_role_label(
        self,
        employee_id: str,
        d: date,
        brand_id: str,
        process_id: str,
    ) -> str:
        return self.get_assignment_type(employee_id, d, brand_id, process_id)

    def get_rest_hours(self, shift_1_id: str, shift_2_id: str) -> float:
        return self.rest_matrix.get((shift_1_id, shift_2_id), 0.0)

    def get_capacity(self, employee_id: str, d: Optional[date] = None) -> Optional[CapacityData]:
        if d is not None:
            return self.daily_capacity.get((employee_id, d))
        return self.capacities.get(employee_id)

    def get_weekly_off_policy(self, employee_id: str, d: Optional[date] = None) -> Optional[WeeklyOffPolicyData]:
        if d is not None:
            return self.daily_weekly_off_policy.get((employee_id, d))
        return self.weekly_off_policies.get(employee_id)


# =============================================================================
# PURE CALCULATION HELPERS
# =============================================================================

def calculate_shift_durations(start: time, end: time, break_mins: int) -> Tuple[int, int, float]:
    """Compute gross minutes, net work minutes, and net work hours for a shift template."""
    start_mins = start.hour * 60 + start.minute
    end_mins = end.hour * 60 + end.minute
    gross_mins = end_mins - start_mins
    if gross_mins < 0:
        gross_mins += 24 * 60
    net_mins = max(0, gross_mins - break_mins)
    net_hours = round(net_mins / 60.0, 2)
    return gross_mins, net_mins, net_hours


def calculate_rest_hours_between_shifts(s1: ShiftData, s2: ShiftData) -> float:
    """Compute hours of rest between shift 1 ending on day d and shift 2 starting on day d+1."""
    end_mins = s1.end_time.hour * 60 + s1.end_time.minute
    start_mins = s2.start_time.hour * 60 + s2.start_time.minute
    mins_to_midnight = (24 * 60) - end_mins
    return round((mins_to_midnight + start_mins) / 60.0, 2)


def _map_effective_dated_records(
    records: List[Any],
    dates: List[date],
) -> Tuple[Dict[date, Any], List[date], List[date]]:
    """Map dates -> single effective record; report overlapping dates and uncovered gap dates."""
    by_date: Dict[date, Any] = {}
    overlap_dates: List[date] = []
    gap_dates: List[date] = []
    for d in dates:
        matching = [
            rec for rec in records
            if (rec.effective_from is None or rec.effective_from <= d)
            and (rec.effective_to is None or rec.effective_to >= d)
        ]
        if len(matching) == 1:
            by_date[d] = matching[0]
        elif len(matching) > 1:
            overlap_dates.append(d)
        else:
            gap_dates.append(d)
    return by_date, overlap_dates, gap_dates


def _select_latest_published_run(
    session: Session,
    roster_month: date,
    region_code: str = "IN-MH",
) -> Optional[RosterRun]:
    """Return latest PUBLISHED RosterRun matching (roster_month, region_code), if any."""
    candidates = session.scalars(
        select(RosterRun)
        .filter(
            RosterRun.roster_month == roster_month,
            RosterRun.status == "PUBLISHED",
        )
        .order_by(RosterRun.published_at.desc(), RosterRun.roster_run_id.desc())
    ).all()
    for run in candidates:
        run_region = "IN-MH"
        if run.notes:
            try:
                parsed = json.loads(run.notes)
                if isinstance(parsed, dict) and parsed.get("region_code"):
                    run_region = str(parsed["region_code"])
            except Exception:
                pass
        if run_region == region_code:
            return run
    return None


def _pick_higher_priority_role(existing_role: Optional[str], candidate_role: str) -> str:
    """Prefer PRIMARY > TEMPORARY > BACKUP when two assignments overlap on the same date."""
    rank = {"PRIMARY": 1, "TEMPORARY": 2, "BACKUP": 3}
    if existing_role is None:
        return candidate_role
    return candidate_role if rank.get(candidate_role, 99) < rank.get(existing_role, 99) else existing_role


# =============================================================================
# CORE DATABASE LOADER
# =============================================================================

def load_v2_scheduling_data(
    session: Session,
    year: int,
    month: int,
    region_code: str = "IN-MH",
) -> V2SchedulingInputData:
    """Load and normalize PostgreSQL inputs for the simplified V2 roster solver."""
    _, last_day = calendar.monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)
    dates = [date(year, month, day) for day in range(1, last_day + 1)]

    container = V2SchedulingInputData(
        year=year,
        month=month,
        start_date=start_date,
        end_date=end_date,
        dates=dates,
        region_code=region_code,
    )

    # 1. Global scheduling defaults (Migration 0008 singleton row id=1)
    db_default = session.scalars(
        select(SchedulingDefault).order_by(SchedulingDefault.default_id.asc())
    ).first()
    if db_default is not None:
        container.scheduling_defaults = SchedulingDefaultsData(
            default_min_offs_per_week=int(db_default.default_min_offs_per_week),
            default_max_offs_per_week=int(db_default.default_max_offs_per_week),
            default_weekly_off_policy_type=str(db_default.default_weekly_off_policy_type),
            is_from_database=True,
        )
    else:
        container.scheduling_defaults = SchedulingDefaultsData(is_from_database=False)
        container.warnings.append(
            DataLoaderWarning(
                code="MISSING_SCHEDULING_DEFAULTS_ROW",
                severity="WARNING",
                message="Table 'scheduling_defaults' has no row; using fallback (min=1, max=2, FLEXIBLE).",
            )
        )

    # 2. Active Shifts & Consecutive-Day Rest Matrix
    db_shifts = session.scalars(
        select(Shift).filter(Shift.is_active == True).order_by(Shift.shift_id.asc())
    ).all()
    for s in db_shifts:
        gross_m, net_m, net_h = calculate_shift_durations(s.start_time, s.end_time, s.break_minutes)
        container.shifts[s.shift_id] = ShiftData(
            shift_id=s.shift_id,
            shift_code=s.shift_code,
            shift_name=s.shift_name,
            start_time=s.start_time,
            end_time=s.end_time,
            break_minutes=int(s.break_minutes),
            gross_duration_minutes=gross_m,
            net_work_minutes=net_m,
            net_work_hours=net_h,
            is_active=bool(s.is_active),
        )
    for s1_id, s1 in container.shifts.items():
        for s2_id, s2 in container.shifts.items():
            container.rest_matrix[(s1_id, s2_id)] = calculate_rest_hours_between_shifts(s1, s2)

    # 3. Pods, Brands, Processes
    for p in session.scalars(select(Pod).order_by(Pod.pod_id.asc())).all():
        container.pods[p.pod_id] = PodData(
            pod_id=p.pod_id,
            pod_code=p.pod_code,
            pod_name=p.pod_name,
            lead_employee_id=p.lead_employee_id,
        )

    for b in session.scalars(
        select(Brand).filter(Brand.active == True).order_by(Brand.brand_id.asc())
    ).all():
        container.brands[b.brand_id] = BrandData(
            brand_id=b.brand_id,
            brand_code=b.brand_code,
            brand_name=b.brand_name,
            staffing_type=b.staffing_type,
            region_code=b.region_code,
            timezone=b.timezone,
            active=bool(b.active),
        )

    for pr in session.scalars(
        select(Process).filter(Process.active == True).order_by(Process.process_id.asc())
    ).all():
        container.processes[pr.process_id] = ProcessData(
            process_id=pr.process_id,
            process_code=pr.process_code,
            process_name=pr.process_name,
            default_daily_hours=float(pr.default_daily_hours),
            active=bool(pr.active),
        )

    # 4. Active Employees & Qualifications
    for e in session.scalars(
        select(Employee).filter(Employee.employment_status == "ACTIVE").order_by(Employee.employee_id.asc())
    ).all():
        container.employees[e.employee_id] = EmployeeData(
            employee_id=e.employee_id,
            employee_code=e.employee_code,
            full_name=e.full_name,
            email=e.email,
            pod_id=e.pod_id,
            daily_capacity_hours=float(e.daily_capacity_hours),
            weekly_capacity_hours=float(e.weekly_capacity_hours),
        )

    db_quals = session.scalars(
        select(EmployeeQualification).filter(EmployeeQualification.is_active == True)
    ).all()
    for q in db_quals:
        if q.employee_id in container.employees and q.process_id in container.processes:
            container.employee_qualifications.setdefault(q.employee_id, set()).add(q.process_id)

    # 5. Employee Capacity (explicit rows + clean master-table fallback when unconfigured)
    db_caps = session.scalars(
        select(EmployeeCapacity)
        .filter(
            EmployeeCapacity.effective_from <= end_date,
            or_(EmployeeCapacity.effective_to.is_(None), EmployeeCapacity.effective_to >= start_date),
        )
        .order_by(EmployeeCapacity.effective_from.asc(), EmployeeCapacity.capacity_id.asc())
    ).all()
    for cap in db_caps:
        if cap.employee_id in container.employees:
            cap_data = CapacityData(
                capacity_id=cap.capacity_id,
                employee_id=cap.employee_id,
                max_hours_per_day=float(cap.max_hours_per_day),
                max_hours_per_week=float(cap.max_hours_per_week),
                min_rest_hours_between_shifts=float(cap.min_rest_hours_between_shifts),
                effective_from=cap.effective_from,
                effective_to=cap.effective_to,
                is_fallback=False,
            )
            container.capacity_records.setdefault(cap.employee_id, []).append(cap_data)

    for emp_id, emp_data in container.employees.items():
        records = container.capacity_records.get(emp_id, [])
        if not records:
            fallback_cap = CapacityData(
                capacity_id=None,
                employee_id=emp_id,
                max_hours_per_day=emp_data.daily_capacity_hours,
                max_hours_per_week=emp_data.weekly_capacity_hours,
                min_rest_hours_between_shifts=11.0,
                effective_from=start_date,
                effective_to=end_date,
                is_fallback=True,
            )
            container.capacities[emp_id] = fallback_cap
            for d in dates:
                container.daily_capacity[(emp_id, d)] = fallback_cap
            container.warnings.append(
                DataLoaderWarning(
                    code="CAPACITY_MASTER_FALLBACK",
                    severity="INFO",
                    message=(
                        f"Employee {emp_id} has no active employee_capacity row for {year}-{month:02d}; "
                        f"using master employee limits ({emp_data.daily_capacity_hours}h/day, {emp_data.weekly_capacity_hours}h/week, 11h rest)."
                    ),
                    employee_id=emp_id,
                )
            )
            continue

        by_date, overlap_dates, _gap_dates = _map_effective_dated_records(records, dates)
        if overlap_dates:
            container.warnings.append(
                DataLoaderWarning(
                    code="OVERLAPPING_EMPLOYEE_CAPACITY",
                    severity="ERROR",
                    message=(
                        f"Employee {emp_id} has overlapping employee_capacity records on {len(overlap_dates)} date(s) "
                        f"(first overlap: {overlap_dates[0]})."
                    ),
                    employee_id=emp_id,
                    conflict_date=overlap_dates[0],
                )
            )
        else:
            for d, cap_data in by_date.items():
                container.daily_capacity[(emp_id, d)] = cap_data
            if len(records) == 1:
                container.capacities[emp_id] = records[0]

    # 6. Weekly-Off Policies (explicit employee policies override scheduling_defaults)
    db_policies = session.scalars(
        select(WeeklyOffPolicy)
        .options(selectinload(WeeklyOffPolicy.days))
        .filter(
            WeeklyOffPolicy.is_active == True,
            WeeklyOffPolicy.effective_from <= end_date,
            or_(WeeklyOffPolicy.effective_to.is_(None), WeeklyOffPolicy.effective_to >= start_date),
        )
        .order_by(WeeklyOffPolicy.effective_from.asc(), WeeklyOffPolicy.weekly_off_policy_id.asc())
    ).all()
    for pol in db_policies:
        if pol.employee_id in container.employees:
            pol_data = WeeklyOffPolicyData(
                policy_id=pol.weekly_off_policy_id,
                employee_id=pol.employee_id,
                offs_per_week=int(pol.offs_per_week),
                max_offs_per_week=(int(pol.max_offs_per_week) if pol.max_offs_per_week is not None else None),
                policy_type=str(pol.policy_type),
                fixed_weekdays=sorted(int(d.weekday) for d in pol.days),
                effective_from=pol.effective_from,
                effective_to=pol.effective_to,
                is_configured=True,
                source="EXPLICIT_POLICY",
            )
            container.weekly_off_policy_records.setdefault(pol.employee_id, []).append(pol_data)

    defaults = container.scheduling_defaults
    for emp_id in container.employees:
        records = container.weekly_off_policy_records.get(emp_id, [])
        default_pol = WeeklyOffPolicyData(
            policy_id=None,
            employee_id=emp_id,
            offs_per_week=defaults.default_min_offs_per_week,
            max_offs_per_week=defaults.default_max_offs_per_week,
            policy_type=defaults.default_weekly_off_policy_type,
            fixed_weekdays=[],
            effective_from=start_date,
            effective_to=end_date,
            is_configured=True,
            source="SCHEDULING_DEFAULTS",
        )
        if not records:
            container.weekly_off_policies[emp_id] = default_pol
            for d in dates:
                container.daily_weekly_off_policy[(emp_id, d)] = default_pol
            continue

        by_date, overlap_dates, gap_dates = _map_effective_dated_records(records, dates)
        if overlap_dates:
            container.unresolved_policy_employees.add(emp_id)
            container.warnings.append(
                DataLoaderWarning(
                    code="OVERLAPPING_WEEKLY_OFF_POLICIES",
                    severity="ERROR",
                    message=(
                        f"Employee {emp_id} has overlapping active weekly_off_policies on {len(overlap_dates)} date(s) "
                        f"(first overlap: {overlap_dates[0]})."
                    ),
                    employee_id=emp_id,
                    conflict_date=overlap_dates[0],
                )
            )
            continue

        for d, pol_data in by_date.items():
            container.daily_weekly_off_policy[(emp_id, d)] = pol_data
        # Any uncovered gap days within the month inherit global scheduling_defaults cleanly
        for d in gap_dates:
            container.daily_weekly_off_policy[(emp_id, d)] = default_pol
        if len(records) == 1 and not gap_dates:
            container.weekly_off_policies[emp_id] = records[0]

    # 7. Employee Assignments (require active assignment AND active qualification)
    db_assignments = session.scalars(
        select(EmployeeAssignment)
        .filter(
            EmployeeAssignment.is_active == True,
            EmployeeAssignment.valid_from <= end_date,
            or_(EmployeeAssignment.valid_to.is_(None), EmployeeAssignment.valid_to >= start_date),
        )
        .order_by(EmployeeAssignment.priority.asc(), EmployeeAssignment.assignment_id.asc())
    ).all()

    for a in db_assignments:
        asg = AssignmentData(
            assignment_id=a.assignment_id,
            employee_id=a.employee_id,
            brand_id=a.brand_id,
            process_id=a.process_id,
            assignment_type=a.assignment_type,
            is_backup=(a.assignment_type == "BACKUP"),
            is_primary=(a.assignment_type == "PRIMARY"),
            priority=int(a.priority),
            valid_from=a.valid_from,
            valid_to=a.valid_to,
            is_active=bool(a.is_active),
        )
        missing_refs: List[str] = []
        if a.employee_id not in container.employees:
            missing_refs.append(f"employee_id={a.employee_id}")
        if a.brand_id not in container.brands:
            missing_refs.append(f"brand_id={a.brand_id}")
        if a.process_id not in container.processes:
            missing_refs.append(f"process_id={a.process_id}")

        if missing_refs:
            container.invalid_assignments.append(asg)
            container.warnings.append(
                DataLoaderWarning(
                    code="INVALID_ASSIGNMENT_REFERENCE",
                    severity="ERROR",
                    message=(
                        f"Assignment {a.assignment_id} references unknown/inactive entity "
                        f"({', '.join(missing_refs)})."
                    ),
                    employee_id=a.employee_id,
                    brand_id=a.brand_id,
                    process_id=a.process_id,
                )
            )
            continue

        if not container.is_qualified(a.employee_id, a.process_id):
            container.unqualified_assignments.append(asg)
            container.warnings.append(
                DataLoaderWarning(
                    code="UNQUALIFIED_ASSIGNMENT_EXCLUDED",
                    severity="WARNING",
                    message=(
                        f"Assignment {a.assignment_id} ({a.employee_id} -> {a.brand_id}/{a.process_id}) "
                        "excluded because employee lacks an active qualification for that process."
                    ),
                    employee_id=a.employee_id,
                    brand_id=a.brand_id,
                    process_id=a.process_id,
                )
            )
            continue

        container.assignments.append(asg)
        bp = (a.brand_id, a.process_id)
        container.eligible_brand_processes.setdefault(a.employee_id, set()).add(bp)
        for d in dates:
            if a.valid_from <= d and (a.valid_to is None or a.valid_to >= d):
                container.daily_eligibility.setdefault((a.employee_id, d), set()).add(bp)
                prev_role = container.daily_assignment_type.get((a.employee_id, d, a.brand_id, a.process_id))
                container.daily_assignment_type[(a.employee_id, d, a.brand_id, a.process_id)] = _pick_higher_priority_role(
                    prev_role, a.assignment_type
                )

    # 8. Public Holidays (region-filtered)
    db_holidays = session.scalars(
        select(PublicHoliday).filter(
            PublicHoliday.is_active == True,
            PublicHoliday.region_code == region_code,
            PublicHoliday.holiday_date >= start_date,
            PublicHoliday.holiday_date <= end_date,
        )
    ).all()
    for h in db_holidays:
        container.public_holidays[h.holiday_date] = PublicHolidayData(
            holiday_id=h.holiday_id,
            holiday_name=h.holiday_name,
            holiday_date=h.holiday_date,
            region_code=h.region_code,
        )

    # 9. Process Working Rules
    db_rules = session.scalars(
        select(ProcessWorkingRule)
        .filter(
            ProcessWorkingRule.is_active == True,
            ProcessWorkingRule.effective_from <= end_date,
            or_(ProcessWorkingRule.effective_to.is_(None), ProcessWorkingRule.effective_to >= start_date),
        )
        .order_by(ProcessWorkingRule.effective_from.asc(), ProcessWorkingRule.working_rule_id.asc())
    ).all()
    for r in db_rules:
        bp = (r.brand_id, r.process_id)
        rule_data = WorkingRuleData(
            working_rule_id=r.working_rule_id,
            brand_id=r.brand_id,
            process_id=r.process_id,
            weekdays={
                0: bool(r.monday),
                1: bool(r.tuesday),
                2: bool(r.wednesday),
                3: bool(r.thursday),
                4: bool(r.friday),
                5: bool(r.saturday),
                6: bool(r.sunday),
            },
            public_holiday_policy=str(r.public_holiday_policy),
            effective_from=r.effective_from,
            effective_to=r.effective_to,
        )
        container.working_rules.setdefault(bp, []).append(rule_data)

    for d in dates:
        wd = d.weekday()
        is_hol = d in container.public_holidays
        op_set: Set[Tuple[str, str]] = set()
        for bp, rules in container.working_rules.items():
            matching = [
                r for r in rules
                if r.effective_from <= d and (r.effective_to is None or r.effective_to >= d)
            ]
            if len(matching) != 1:
                continue
            rule = matching[0]
            if rule.weekdays.get(wd, False) and (not is_hol or rule.public_holiday_policy == "WORK"):
                op_set.add(bp)
        container.operating_processes[d] = op_set

    # 10. Coverage Requirements
    db_cov = session.scalars(
        select(CoverageRequirement)
        .filter(
            CoverageRequirement.is_active == True,
            CoverageRequirement.effective_from <= end_date,
            or_(CoverageRequirement.effective_to.is_(None), CoverageRequirement.effective_to >= start_date),
        )
        .order_by(CoverageRequirement.effective_from.asc(), CoverageRequirement.coverage_requirement_id.asc())
    ).all()
    for cov in db_cov:
        bp = (cov.brand_id, cov.process_id)
        req_hours = float(cov.required_hours_per_employee)
        cov_data = CoverageRequirementData(
            coverage_requirement_id=cov.coverage_requirement_id,
            brand_id=cov.brand_id,
            process_id=cov.process_id,
            minimum_staff=int(cov.minimum_staff),
            maximum_staff=(int(cov.maximum_staff) if cov.maximum_staff is not None else None),
            required_hours_per_employee=req_hours,
            required_minutes_per_employee=int(round(req_hours * 60)),
            effective_from=cov.effective_from,
            effective_to=cov.effective_to,
        )
        container.coverage_requirements.setdefault(bp, []).append(cov_data)

    for bp, reqs in container.coverage_requirements.items():
        for d in dates:
            matching = [
                req for req in reqs
                if req.effective_from <= d and (req.effective_to is None or req.effective_to >= d)
            ]
            if len(matching) == 1:
                req = matching[0]
                container.daily_coverage[(bp[0], bp[1], d)] = (
                    req.minimum_staff,
                    req.maximum_staff,
                    req.required_hours_per_employee,
                )

    # 11. Absences (LEAVE > COMP_OFF > UNAVAILABLE; only APPROVED blocks)
    db_leaves = session.scalars(
        select(LeaveRequest).filter(
            LeaveRequest.start_date <= end_date,
            LeaveRequest.end_date >= start_date,
        )
    ).all()
    db_compoffs = session.scalars(
        select(CompOff).filter(
            CompOff.comp_off_date >= start_date,
            CompOff.comp_off_date <= end_date,
        )
    ).all()
    db_avails = session.scalars(
        select(EmployeeAvailability).filter(
            EmployeeAvailability.availability_date >= start_date,
            EmployeeAvailability.availability_date <= end_date,
        )
    ).all()

    leave_map: Dict[Tuple[str, date], List[LeaveRequest]] = {}
    for l in db_leaves:
        if l.status == "APPROVED" and l.employee_id in container.employees:
            cur = max(l.start_date, start_date)
            fin = min(l.end_date, end_date)
            while cur <= fin:
                leave_map.setdefault((l.employee_id, cur), []).append(l)
                cur += timedelta(days=1)

    compoff_map: Dict[Tuple[str, date], List[CompOff]] = {}
    for c in db_compoffs:
        if c.status == "APPROVED" and c.employee_id in container.employees:
            compoff_map.setdefault((c.employee_id, c.comp_off_date), []).append(c)

    unavail_map: Dict[Tuple[str, date], List[EmployeeAvailability]] = {}
    for av in db_avails:
        if av.availability_status == "UNAVAILABLE" and av.employee_id in container.employees:
            unavail_map.setdefault((av.employee_id, av.availability_date), []).append(av)

    for emp_id in container.employees:
        for d in dates:
            key = (emp_id, d)
            leave_recs = sorted(leave_map.get(key, []), key=lambda r: r.leave_request_id)
            compoff_recs = sorted(compoff_map.get(key, []), key=lambda r: r.comp_off_id)
            unavail_recs = sorted(unavail_map.get(key, []), key=lambda r: r.availability_id)
            total_recs = len(leave_recs) + len(compoff_recs) + len(unavail_recs)
            if total_recs == 0:
                continue

            all_ids = (
                [r.leave_request_id for r in leave_recs]
                + [r.comp_off_id for r in compoff_recs]
                + [r.availability_id for r in unavail_recs]
            )
            if leave_recs:
                rec = leave_recs[0]
                winner_id = rec.leave_request_id
                atype, stbl, details = "LEAVE", "leave_requests", rec.leave_type
            elif compoff_recs:
                rec = compoff_recs[0]
                winner_id = rec.comp_off_id
                atype, stbl, details = "COMP_OFF", "comp_offs", "COMP_OFF"
            else:
                rec = unavail_recs[0]
                winner_id = rec.availability_id
                atype, stbl, details = "UNAVAILABLE", "employee_availability", (rec.reason or "UNAVAILABLE")

            overlapping = [sid for sid in all_ids if sid != winner_id]
            container.absences[key] = AbsenceRecord(
                employee_id=emp_id,
                work_date=d,
                absence_type=atype,
                source_id=winner_id,
                source_table=stbl,
                details=details,
                overlapping_source_ids=overlapping,
            )
            if total_recs > 1:
                container.warnings.append(
                    DataLoaderWarning(
                        code="OVERLAPPING_ABSENCE_RECORDS",
                        severity="INFO",
                        message=(
                            f"Employee {emp_id} has {total_recs} overlapping absence records on {d} "
                            f"({', '.join(all_ids)}). Precedence applied: {atype} ({winner_id})."
                        ),
                        employee_id=emp_id,
                        conflict_date=d,
                    )
                )

    # 12. Simple Employee Weekly-Off Preferences (PREFERRED_OFF only; no group ranking)
    db_prefs = session.scalars(
        select(EmployeePreference)
        .filter(EmployeePreference.is_active == True)
        .order_by(EmployeePreference.employee_id.asc(), EmployeePreference.preference_id.asc())
    ).all()
    for pref in db_prefs:
        if pref.employee_id not in container.employees:
            continue
        if pref.preference_type != "PREFERRED_OFF":
            container.ignored_preference_ids.append(pref.preference_id)
            continue

        if pref.specific_date is not None:
            targets = [pref.specific_date] if (start_date <= pref.specific_date <= end_date) else []
        elif pref.weekday is not None:
            targets = [d for d in dates if d.weekday() == int(pref.weekday)]
        else:
            targets = []

        container.weekly_off_preferences.append(
            WeeklyOffPreferenceData(
                preference_id=pref.preference_id,
                employee_id=pref.employee_id,
                preference_type="PREFERRED_OFF",
                weekday=(int(pref.weekday) if pref.weekday is not None else None),
                specific_date=pref.specific_date,
                weight=int(pref.weight),
                target_dates=targets,
            )
        )

    # 13. Historical Published Day-0 Shift (Zero Fabrication)
    day_0_date = start_date - timedelta(days=1)
    prev_month_date = date(day_0_date.year, day_0_date.month, 1)
    container.prior_month = prev_month_date
    published_prev = _select_latest_published_run(session, prev_month_date, region_code=region_code)

    if published_prev is not None:
        container.published_prior_run_id = int(published_prev.roster_run_id)
        rows = session.execute(
            text(
                "SELECT employee_id, status, shift_id "
                "FROM roster_day_schedules "
                "WHERE roster_run_id = :run_id AND work_date = :day_0_date;"
            ),
            {"run_id": published_prev.roster_run_id, "day_0_date": day_0_date},
        ).fetchall()
        day_0_present_emps: Set[str] = set()
        for emp_id, status, shift_id in rows:
            day_0_present_emps.add(emp_id)
            if status == "WORK" and shift_id in container.shifts:
                s_data = container.shifts[shift_id]
                container.day_0_shifts[emp_id] = HistoricalShiftData(
                    employee_id=emp_id,
                    work_date=day_0_date,
                    shift_id=shift_id,
                    shift_end_time=s_data.end_time,
                    status=status,
                )
        missing_day_0 = sorted(eid for eid in container.employees if eid not in day_0_present_emps)
        container.missing_day_0_employees = missing_day_0
        if missing_day_0:
            sample = ", ".join(missing_day_0[:5])
            suffix = f" (+{len(missing_day_0) - 5} more)" if len(missing_day_0) > 5 else ""
            container.warnings.append(
                DataLoaderWarning(
                    code="PARTIAL_HISTORICAL_REST_DATA_MISSING",
                    severity="WARNING",
                    message=(
                        f"Published previous month ({prev_month_date.strftime('%Y-%m')}, run {published_prev.roster_run_id}) "
                        f"has no Day 0 ({day_0_date}) schedule for {len(missing_day_0)} active employee(s) ({sample}{suffix}). "
                        "Day 1 shift rest could not be verified for those employees without fabricating history."
                    ),
                )
            )
    else:
        container.published_prior_run_id = None
        container.missing_day_0_employees = sorted(container.employees.keys())
        container.warnings.append(
            DataLoaderWarning(
                code="HISTORICAL_REST_DATA_MISSING",
                severity="WARNING",
                message=(
                    f"Previous month ({prev_month_date.strftime('%Y-%m')}) roster is unpublished. "
                    "Day 1 shift rest cannot be verified against Month M-1 Day 0; history was not fabricated."
                ),
            )
        )
        container.warnings.append(
            DataLoaderWarning(
                code="HISTORICAL_CAPACITY_DATA_MISSING",
                severity="INFO",
                message=(
                    f"Previous month ({prev_month_date.strftime('%Y-%m')}) roster is unpublished. "
                    "Boundary-week capacity and opening-week weekly-off compliance could not be verified across prior-month days."
                ),
            )
        )

    return container
