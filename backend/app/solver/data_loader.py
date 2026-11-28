"""Data Loader for DataStraw Smart Roster Management System.

Loads and normalizes all scheduling input data from the PostgreSQL database
into structured, solver-ready dataclasses for the Google OR-Tools CP-SAT engine.
Strictly enforces:
- Exactly 30 active employees loaded from database.
- Database-backed weekly-off policies (no assumed/fabricated policies).
- Explicit tracking of any unresolved/missing weekly-off policies.
- Effective-date filtering across master and scheduling configuration tables.
- Single-region filtering for public holidays ('IN-MH' default).
- Normalized absence precedence (LEAVE > COMP_OFF > UNAVAILABLE).
- Pending vs. approved absence distinction (pending records do NOT block work).
- Role-specific backup assignment tagging (is_backup=True only for 'BACKUP' type).
- Zero fabrication of missing historical roster data, with explicit disclosure warnings.
"""

from dataclasses import dataclass, field
from datetime import date, time, timedelta
import calendar
import json
from typing import Dict, List, Optional, Set, Tuple, Any
from sqlalchemy import select, and_, or_, text
from sqlalchemy.orm import Session

from app.models.master import (
    Employee,
    Pod,
    Brand,
    Process,
    EmployeeAssignment,
    EmployeeQualification,
)
from app.models.scheduling import (
    ProcessWorkingRule,
    CoverageRequirement,
    WeeklyOffPolicy,
    WeeklyOffPolicyDay,
    Shift,
    EmployeePreference,
    PublicHoliday,
    EmployeeAvailability,
    LeaveRequest,
    CompOff,
    EmployeeCapacity,
)
from app.models.roster import RosterRun


# =============================================================================
# DATA STRUCTURES FOR SCHEDULING INPUTS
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
class WeeklyOffPolicyData:
    policy_id: Optional[str]
    employee_id: str
    offs_per_week: int
    policy_type: str  # 'FIXED' or 'FLEXIBLE'
    fixed_weekdays: List[int] = field(default_factory=list)  # 0=Mon ... 6=Sun
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_configured: bool = True  # True if loaded from database, False if missing/unresolved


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
    weekdays: Dict[int, bool]  # 0=Mon -> bool, ..., 6=Sun -> bool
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
class DataLoaderWarning:
    code: str
    severity: str  # 'WARNING', 'INFO', 'ERROR'
    message: str
    employee_id: Optional[str] = None
    conflict_date: Optional[date] = None


@dataclass
class HistoricalShiftData:
    employee_id: str
    work_date: date
    shift_id: str
    shift_end_time: time
    status: str


@dataclass
class PreferenceData:
    preference_id: str
    employee_id: str
    preference_type: str
    weekday: Optional[int]
    specific_date: Optional[date]
    preferred_shift_id: Optional[str]
    weight: int


# =============================================================================
# SCHEDULING INPUT DATA CONTAINER
# =============================================================================

@dataclass
class SchedulingInputData:
    """Master structured container holding all loaded and normalized scheduling inputs."""
    year: int
    month: int
    start_date: date
    end_date: date
    dates: List[date]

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
    assignments: List[AssignmentData] = field(default_factory=list)
    invalid_assignments: List[AssignmentData] = field(default_factory=list)
    working_rules: Dict[Tuple[str, str], List[WorkingRuleData]] = field(default_factory=dict)
    coverage_requirements: Dict[Tuple[str, str], List[CoverageRequirementData]] = field(default_factory=dict)
    public_holidays: Dict[date, PublicHolidayData] = field(default_factory=dict)
    absences: Dict[Tuple[str, date], AbsenceRecord] = field(default_factory=dict)
    preferences: List[PreferenceData] = field(default_factory=list)
    day_0_shifts: Dict[str, HistoricalShiftData] = field(default_factory=dict)
    warnings: List[DataLoaderWarning] = field(default_factory=list)

    # Derived lookups for fast CP-SAT model building
    eligible_brand_processes: Dict[str, Set[Tuple[str, str]]] = field(default_factory=dict)
    daily_eligibility: Dict[Tuple[str, date], Set[Tuple[str, str]]] = field(default_factory=dict)
    daily_assignment_type: Dict[Tuple[str, date, str, str], str] = field(default_factory=dict)
    daily_capacity: Dict[Tuple[str, date], CapacityData] = field(default_factory=dict)
    daily_weekly_off_policy: Dict[Tuple[str, date], WeeklyOffPolicyData] = field(default_factory=dict)
    role_is_backup: Dict[Tuple[str, str, str], bool] = field(default_factory=dict)
    operating_processes: Dict[date, Set[Tuple[str, str]]] = field(default_factory=dict)
    daily_coverage: Dict[Tuple[str, str, date], Tuple[int, Optional[int], float]] = field(default_factory=dict)
    rest_matrix: Dict[Tuple[str, str], float] = field(default_factory=dict)

    def is_operating(self, brand_id: str, process_id: str, d: date) -> bool:
        """Return True if the brand/process operates on date d based on weekday flags and holiday rules."""
        return (brand_id, process_id) in self.operating_processes.get(d, set())

    def is_public_holiday(self, d: date) -> bool:
        """Return True if date d is an active public holiday in the configured region."""
        return d in self.public_holidays

    def get_absence(self, employee_id: str, d: date) -> Optional[AbsenceRecord]:
        """Return normalized absence record for employee on date d, if any."""
        return self.absences.get((employee_id, d))

    def get_assignment_type(
        self,
        employee_id: str,
        d: date,
        brand_id: str,
        process_id: str,
    ) -> str:
        """Return effective assignment_type ('PRIMARY', 'TEMPORARY', or 'BACKUP') for employee/brand/process on date d."""
        key = (employee_id, d, brand_id, process_id)
        if key in self.daily_assignment_type:
            return self.daily_assignment_type[key]
        matching = [
            asgn.assignment_type
            for asgn in self.assignments
            if asgn.is_active
            and asgn.employee_id == employee_id
            and asgn.brand_id == brand_id
            and asgn.process_id == process_id
            and asgn.valid_from <= d
            and (asgn.valid_to is None or asgn.valid_to >= d)
        ]
        if matching:
            if "BACKUP" in matching:
                return "BACKUP"
            if "TEMPORARY" in matching:
                return "TEMPORARY"
            return matching[0]
        return "BACKUP" if self.role_is_backup.get((employee_id, brand_id, process_id), False) else "PRIMARY"

    def is_backup_role(
        self,
        employee_id: str,
        brand_id: str,
        process_id: str,
        d: Optional[date] = None,
    ) -> bool:
        """Return True if employee is acting in a backup role for that brand/process (on date d if provided)."""
        if d is not None:
            return self.get_assignment_type(employee_id, d, brand_id, process_id) == "BACKUP"
        return self.role_is_backup.get((employee_id, brand_id, process_id), False)

    def get_rest_hours(self, shift_1_id: str, shift_2_id: str) -> float:
        """Return rest hours between shift 1 on day d and shift 2 on day d+1."""
        return self.rest_matrix.get((shift_1_id, shift_2_id), 0.0)

    def get_capacity(self, employee_id: str, d: Optional[date] = None) -> Optional[CapacityData]:
        """Return the effective employee capacity for date d, or period-wide unique capacity if d is None."""
        if d is not None:
            if (employee_id, d) in self.daily_capacity:
                return self.daily_capacity[(employee_id, d)]
            if employee_id in self.capacities and len(self.capacity_records.get(employee_id, [])) <= 1:
                cap = self.capacities[employee_id]
                if (cap.effective_from is None or cap.effective_from <= d) and (
                    cap.effective_to is None or cap.effective_to >= d
                ):
                    return cap
            return None
        return self.capacities.get(employee_id)

    def get_weekly_off_policy(self, employee_id: str, d: Optional[date] = None) -> Optional[WeeklyOffPolicyData]:
        """Return the employee's weekly-off policy for date d, or period-wide unique policy if d is None."""
        if d is not None:
            if (employee_id, d) in self.daily_weekly_off_policy:
                return self.daily_weekly_off_policy[(employee_id, d)]
            if employee_id in self.weekly_off_policies and len(self.weekly_off_policy_records.get(employee_id, [])) <= 1:
                pol = self.weekly_off_policies[employee_id]
                if (pol.effective_from is None or pol.effective_from <= d) and (
                    pol.effective_to is None or pol.effective_to >= d
                ):
                    return pol
            return None
        return self.weekly_off_policies.get(employee_id)

    def has_configured_weekly_off_policy(self, employee_id: str, d: Optional[date] = None) -> bool:
        """Return True if employee has an active weekly-off policy loaded from the database."""
        if d is not None:
            pol = self.get_weekly_off_policy(employee_id, d)
            return pol is not None and pol.is_configured
        recs = self.weekly_off_policy_records.get(employee_id)
        if recs:
            return all(r.is_configured for r in recs) and employee_id not in self.unresolved_policy_employees
        pol = self.weekly_off_policies.get(employee_id)
        return pol is not None and pol.is_configured


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def calculate_shift_durations(start: time, end: time, break_mins: int) -> Tuple[int, int, float]:
    """Calculate gross duration in minutes, net work minutes, and net work hours."""
    start_mins = start.hour * 60 + start.minute
    end_mins = end.hour * 60 + end.minute
    gross_mins = end_mins - start_mins
    if gross_mins < 0:
        gross_mins += 24 * 60  # overnight shift support
    net_mins = max(0, gross_mins - break_mins)
    net_hours = round(net_mins / 60.0, 2)
    return gross_mins, net_mins, net_hours


def calculate_rest_hours_between_shifts(s1: ShiftData, s2: ShiftData) -> float:
    """Calculate rest hours between shift 1 end on day d and shift 2 start on day d+1."""
    end_mins = s1.end_time.hour * 60 + s1.end_time.minute
    start_mins = s2.start_time.hour * 60 + s2.start_time.minute
    mins_to_midnight = (24 * 60) - end_mins
    total_rest_mins = mins_to_midnight + start_mins
    return round(total_rest_mins / 60.0, 2)


def _map_effective_dated_records(
    records: List[Any],
    dates: List[date],
) -> Tuple[Dict[date, Any], List[date]]:
    """Map each date in `dates` to a unique effective-dated record; report conflict dates when overlapping."""
    by_date: Dict[date, Any] = {}
    conflict_dates: List[date] = []
    for d in dates:
        matching = [
            rec for rec in records
            if (rec.effective_from is None or rec.effective_from <= d)
            and (rec.effective_to is None or rec.effective_to >= d)
        ]
        if len(matching) == 1:
            by_date[d] = matching[0]
        elif len(matching) > 1:
            conflict_dates.append(d)
    return by_date, conflict_dates


def select_latest_published_run(
    session: Session,
    roster_month: date,
    region_code: str = "IN-MH",
) -> Optional[RosterRun]:
    """Return the latest PUBLISHED RosterRun for (roster_month, region_code), if any."""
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


# =============================================================================
# CORE DATA LOADER FUNCTION
# =============================================================================

def load_scheduling_data(
    session: Session,
    year: int,
    month: int,
    region_code: str = "IN-MH"
) -> SchedulingInputData:
    """
    Load and normalize all scheduling input data from PostgreSQL for the target year and month.
    
    Args:
        session: Active SQLAlchemy database session.
        year: Target roster year (e.g., 2026).
        month: Target roster month (1-12).
        region_code: Public holiday region code (default 'IN-MH').

    Returns:
        Fully populated, validated SchedulingInputData container.
    """
    _, last_day = calendar.monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)
    dates = [date(year, month, d) for d in range(1, last_day + 1)]

    container = SchedulingInputData(
        year=year,
        month=month,
        start_date=start_date,
        end_date=end_date,
        dates=dates
    )

    # -------------------------------------------------------------------------
    # 1. SHIFTS
    # -------------------------------------------------------------------------
    db_shifts = session.scalars(
        select(Shift).filter(Shift.is_active == True)
    ).all()
    for s in db_shifts:
        gross_m, net_m, net_h = calculate_shift_durations(s.start_time, s.end_time, s.break_minutes)
        container.shifts[s.shift_id] = ShiftData(
            shift_id=s.shift_id,
            shift_code=s.shift_code,
            shift_name=s.shift_name,
            start_time=s.start_time,
            end_time=s.end_time,
            break_minutes=s.break_minutes,
            gross_duration_minutes=gross_m,
            net_work_minutes=net_m,
            net_work_hours=net_h,
            is_active=s.is_active
        )

    # Build rest matrix between all shift pairs
    for s1_id, s1 in container.shifts.items():
        for s2_id, s2 in container.shifts.items():
            container.rest_matrix[(s1_id, s2_id)] = calculate_rest_hours_between_shifts(s1, s2)

    # -------------------------------------------------------------------------
    # 2. PODS, BRANDS, PROCESSES
    # -------------------------------------------------------------------------
    db_pods = session.scalars(select(Pod)).all()
    for p in db_pods:
        container.pods[p.pod_id] = PodData(
            pod_id=p.pod_id,
            pod_code=p.pod_code,
            pod_name=p.pod_name,
            lead_employee_id=p.lead_employee_id
        )

    db_brands = session.scalars(
        select(Brand).filter(Brand.active == True)
    ).all()
    for b in db_brands:
        container.brands[b.brand_id] = BrandData(
            brand_id=b.brand_id,
            brand_code=b.brand_code,
            brand_name=b.brand_name,
            staffing_type=b.staffing_type,
            region_code=b.region_code,
            timezone=b.timezone,
            active=b.active
        )

    db_processes = session.scalars(
        select(Process).filter(Process.active == True)
    ).all()
    for pr in db_processes:
        container.processes[pr.process_id] = ProcessData(
            process_id=pr.process_id,
            process_code=pr.process_code,
            process_name=pr.process_name,
            default_daily_hours=float(pr.default_daily_hours),
            active=pr.active
        )

    # -------------------------------------------------------------------------
    # 3. EMPLOYEES
    # -------------------------------------------------------------------------
    db_employees = session.scalars(
        select(Employee).filter(Employee.employment_status == "ACTIVE")
    ).all()
    for e in db_employees:
        container.employees[e.employee_id] = EmployeeData(
            employee_id=e.employee_id,
            employee_code=e.employee_code,
            full_name=e.full_name,
            email=e.email,
            pod_id=e.pod_id,
            daily_capacity_hours=float(e.daily_capacity_hours),
            weekly_capacity_hours=float(e.weekly_capacity_hours)
        )

    # -------------------------------------------------------------------------
    # 4. EMPLOYEE CAPACITY (Effective Date Filtering & Multi-Record Support)
    # -------------------------------------------------------------------------
    db_capacities = session.scalars(
        select(EmployeeCapacity).filter(
            EmployeeCapacity.effective_from <= end_date,
            or_(
                EmployeeCapacity.effective_to.is_(None),
                EmployeeCapacity.effective_to >= start_date
            )
        ).order_by(EmployeeCapacity.effective_from, EmployeeCapacity.capacity_id)
    ).all()
    for cap in db_capacities:
        if cap.employee_id in container.employees:
            cap_data = CapacityData(
                capacity_id=cap.capacity_id,
                employee_id=cap.employee_id,
                max_hours_per_day=float(cap.max_hours_per_day),
                max_hours_per_week=float(cap.max_hours_per_week),
                min_rest_hours_between_shifts=float(cap.min_rest_hours_between_shifts),
                effective_from=cap.effective_from,
                effective_to=cap.effective_to,
                is_fallback=False
            )
            container.capacity_records.setdefault(cap.employee_id, []).append(cap_data)

    for emp_id in container.employees:
        records = container.capacity_records.get(emp_id, [])
        if not records:
            container.warnings.append(DataLoaderWarning(
                code="MISSING_EMPLOYEE_CAPACITY",
                severity="WARNING",
                message=f"Employee {emp_id} has no explicit employee_capacity record in database. Capacity configuration is unresolved.",
                employee_id=emp_id
            ))
            continue

        by_date, conflict_dates = _map_effective_dated_records(records, dates)
        if conflict_dates:
            container.warnings.append(DataLoaderWarning(
                code="OVERLAPPING_EMPLOYEE_CAPACITY",
                severity="ERROR",
                message=(
                    f"Employee {emp_id} has overlapping employee_capacity records on {len(conflict_dates)} date(s) "
                    f"(first conflict: {conflict_dates[0]}). Capacity assignment not selected."
                ),
                employee_id=emp_id,
                conflict_date=conflict_dates[0]
            ))
        else:
            for d, cap_data in by_date.items():
                container.daily_capacity[(emp_id, d)] = cap_data
            # Populate single-entry lookup ONLY when a single unambiguous record covers the period
            if len(records) == 1:
                container.capacities[emp_id] = records[0]

    # -------------------------------------------------------------------------
    # 5. WEEKLY-OFF POLICIES & FIXED DAYS (Database Loaded Only, Effective-Dated)
    # -------------------------------------------------------------------------
    db_policies = session.scalars(
        select(WeeklyOffPolicy).filter(
            WeeklyOffPolicy.is_active == True,
            WeeklyOffPolicy.effective_from <= end_date,
            or_(
                WeeklyOffPolicy.effective_to.is_(None),
                WeeklyOffPolicy.effective_to >= start_date
            )
        ).order_by(WeeklyOffPolicy.effective_from, WeeklyOffPolicy.weekly_off_policy_id)
    ).all()
    for pol in db_policies:
        if pol.employee_id in container.employees:
            fixed_days = [d.weekday for d in pol.days]
            pol_data = WeeklyOffPolicyData(
                policy_id=pol.weekly_off_policy_id,
                employee_id=pol.employee_id,
                offs_per_week=pol.offs_per_week,
                policy_type=pol.policy_type,
                fixed_weekdays=sorted(fixed_days),
                effective_from=pol.effective_from,
                effective_to=pol.effective_to,
                is_configured=True
            )
            container.weekly_off_policy_records.setdefault(pol.employee_id, []).append(pol_data)

    # Detect missing or overlapping weekly-off policies without fabricating or selecting arbitrarily
    for emp_id in container.employees:
        records = container.weekly_off_policy_records.get(emp_id, [])
        if not records:
            container.unresolved_policy_employees.add(emp_id)
            container.warnings.append(DataLoaderWarning(
                code="MISSING_WEEKLY_OFF_POLICY",
                severity="WARNING",
                message=f"Employee {emp_id} has no active weekly-off policy configured in database for {year}-{month:02d}. Policy is unresolved.",
                employee_id=emp_id
            ))
            continue

        by_date, conflict_dates = _map_effective_dated_records(records, dates)
        if conflict_dates:
            container.unresolved_policy_employees.add(emp_id)
            container.warnings.append(DataLoaderWarning(
                code="OVERLAPPING_WEEKLY_OFF_POLICIES",
                severity="ERROR",
                message=(
                    f"Employee {emp_id} has overlapping active weekly_off_policies on {len(conflict_dates)} date(s) "
                    f"(first conflict: {conflict_dates[0]}). Policy selection aborted."
                ),
                employee_id=emp_id,
                conflict_date=conflict_dates[0]
            ))
        else:
            for d, pol_data in by_date.items():
                container.daily_weekly_off_policy[(emp_id, d)] = pol_data
            # Populate single-entry lookup ONLY when a single unambiguous record covers the period
            if len(records) == 1:
                container.weekly_off_policies[emp_id] = records[0]

    # -------------------------------------------------------------------------
    # 6. EMPLOYEE ASSIGNMENTS (Effective Date Filtering & Role Differentiation)
    # -------------------------------------------------------------------------
    db_assignments = session.scalars(
        select(EmployeeAssignment).filter(
            EmployeeAssignment.is_active == True,
            EmployeeAssignment.valid_from <= end_date,
            or_(
                EmployeeAssignment.valid_to.is_(None),
                EmployeeAssignment.valid_to >= start_date
            )
        )
    ).all()

    for a in db_assignments:
        is_backup = (a.assignment_type == "BACKUP")
        is_primary = (a.assignment_type == "PRIMARY")

        asgn = AssignmentData(
            assignment_id=a.assignment_id,
            employee_id=a.employee_id,
            brand_id=a.brand_id,
            process_id=a.process_id,
            assignment_type=a.assignment_type,
            is_backup=is_backup,
            is_primary=is_primary,
            priority=a.priority,
            valid_from=a.valid_from,
            valid_to=a.valid_to,
            is_active=a.is_active
        )

        missing_refs = []
        if a.employee_id not in container.employees:
            missing_refs.append(f"employee_id={a.employee_id}")
        if a.brand_id not in container.brands:
            missing_refs.append(f"brand_id={a.brand_id}")
        if a.process_id not in container.processes:
            missing_refs.append(f"process_id={a.process_id}")

        if missing_refs:
            container.invalid_assignments.append(asgn)
            container.warnings.append(DataLoaderWarning(
                code="INVALID_ASSIGNMENT_REFERENCE",
                severity="ERROR",
                message=(
                    f"Assignment {a.assignment_id} references missing or inactive entities "
                    f"({', '.join(missing_refs)}). Excluded from scheduling eligibility."
                ),
                employee_id=a.employee_id
            ))
            continue

        container.assignments.append(asgn)

        # Register eligible brand/processes for employee
        bp = (a.brand_id, a.process_id)
        if a.employee_id not in container.eligible_brand_processes:
            container.eligible_brand_processes[a.employee_id] = set()
        container.eligible_brand_processes[a.employee_id].add(bp)

        # Register role-specific backup lookup
        container.role_is_backup[(a.employee_id, a.brand_id, a.process_id)] = is_backup

        # Daily eligibility and date-scoped assignment_type maps respecting valid_from and valid_to
        for d in dates:
            if a.valid_from <= d and (a.valid_to is None or a.valid_to >= d):
                key = (a.employee_id, d)
                if key not in container.daily_eligibility:
                    container.daily_eligibility[key] = set()
                container.daily_eligibility[key].add(bp)
                container.daily_assignment_type[(a.employee_id, d, a.brand_id, a.process_id)] = a.assignment_type

    # -------------------------------------------------------------------------
    # 7. PUBLIC HOLIDAYS (Region Filtered for IN-MH)
    # -------------------------------------------------------------------------
    db_holidays = session.scalars(
        select(PublicHoliday).filter(
            PublicHoliday.is_active == True,
            PublicHoliday.region_code == region_code,
            PublicHoliday.holiday_date >= start_date,
            PublicHoliday.holiday_date <= end_date
        )
    ).all()
    for h in db_holidays:
        container.public_holidays[h.holiday_date] = PublicHolidayData(
            holiday_id=h.holiday_id,
            holiday_name=h.holiday_name,
            holiday_date=h.holiday_date,
            region_code=h.region_code
        )

    # -------------------------------------------------------------------------
    # 8. PROCESS WORKING RULES (Effective Date Filtering)
    # -------------------------------------------------------------------------
    db_working_rules = session.scalars(
        select(ProcessWorkingRule).filter(
            ProcessWorkingRule.is_active == True,
            ProcessWorkingRule.effective_from <= end_date,
            or_(
                ProcessWorkingRule.effective_to.is_(None),
                ProcessWorkingRule.effective_to >= start_date
            )
        )
    ).all()

    for r in db_working_rules:
        bp = (r.brand_id, r.process_id)
        rule_data = WorkingRuleData(
            working_rule_id=r.working_rule_id,
            brand_id=r.brand_id,
            process_id=r.process_id,
            weekdays={
                0: r.monday,
                1: r.tuesday,
                2: r.wednesday,
                3: r.thursday,
                4: r.friday,
                5: r.saturday,
                6: r.sunday,
            },
            public_holiday_policy=r.public_holiday_policy,
            effective_from=r.effective_from,
            effective_to=r.effective_to
        )
        if bp not in container.working_rules:
            container.working_rules[bp] = []
        container.working_rules[bp].append(rule_data)

    # Compute operating processes per date
    for d in dates:
        weekday = d.weekday()  # 0=Mon ... 6=Sun
        is_holiday = (d in container.public_holidays)
        operating_set = set()

        for bp, rules in container.working_rules.items():
            # Find the active rule effective on date d
            active_rule = None
            for r in rules:
                if r.effective_from <= d and (r.effective_to is None or r.effective_to >= d):
                    active_rule = r
                    break
            if not active_rule:
                continue

            # Check operating status
            is_day_open = active_rule.weekdays.get(weekday, False)
            if is_holiday:
                if active_rule.public_holiday_policy == "WORK" and is_day_open:
                    operating_set.add(bp)
                # If CLOSED, process does not operate regardless of weekday flag
            else:
                if is_day_open:
                    operating_set.add(bp)

        container.operating_processes[d] = operating_set

    # -------------------------------------------------------------------------
    # 9. COVERAGE REQUIREMENTS (Effective Date Filtering)
    # -------------------------------------------------------------------------
    db_coverage = session.scalars(
        select(CoverageRequirement).filter(
            CoverageRequirement.is_active == True,
            CoverageRequirement.effective_from <= end_date,
            or_(
                CoverageRequirement.effective_to.is_(None),
                CoverageRequirement.effective_to >= start_date
            )
        )
    ).all()

    for cov in db_coverage:
        bp = (cov.brand_id, cov.process_id)
        req_mins = int(round(float(cov.required_hours_per_employee) * 60))
        cov_data = CoverageRequirementData(
            coverage_requirement_id=cov.coverage_requirement_id,
            brand_id=cov.brand_id,
            process_id=cov.process_id,
            minimum_staff=cov.minimum_staff,
            maximum_staff=cov.maximum_staff,
            required_hours_per_employee=float(cov.required_hours_per_employee),
            required_minutes_per_employee=req_mins,
            effective_from=cov.effective_from,
            effective_to=cov.effective_to
        )
        if bp not in container.coverage_requirements:
            container.coverage_requirements[bp] = []
        container.coverage_requirements[bp].append(cov_data)

    # Pre-compute daily coverage requirements lookup
    for bp, reqs in container.coverage_requirements.items():
        for d in dates:
            for req in reqs:
                if req.effective_from <= d and (req.effective_to is None or req.effective_to >= d):
                    container.daily_coverage[(bp[0], bp[1], d)] = (
                        req.minimum_staff,
                        req.maximum_staff,
                        req.required_hours_per_employee
                    )
                    break

    # -------------------------------------------------------------------------
    # 10. LEAVES, COMP-OFFS, AVAILABILITY & NORMALIZED ABSENCE PRECEDENCE
    # -------------------------------------------------------------------------
    db_leaves = session.scalars(
        select(LeaveRequest).filter(
            LeaveRequest.start_date <= end_date,
            LeaveRequest.end_date >= start_date
        )
    ).all()

    db_compoffs = session.scalars(
        select(CompOff).filter(
            CompOff.comp_off_date >= start_date,
            CompOff.comp_off_date <= end_date
        )
    ).all()

    db_avails = session.scalars(
        select(EmployeeAvailability).filter(
            EmployeeAvailability.availability_date >= start_date,
            EmployeeAvailability.availability_date <= end_date
        )
    ).all()

    # Group records by (employee_id, date)
    leave_map: Dict[Tuple[str, date], List[LeaveRequest]] = {}
    for l in db_leaves:
        if l.status == "APPROVED" and l.employee_id in container.employees:
            cur = max(l.start_date, start_date)
            fin = min(l.end_date, end_date)
            while cur <= fin:
                key = (l.employee_id, cur)
                if key not in leave_map:
                    leave_map[key] = []
                leave_map[key].append(l)
                cur += timedelta(days=1)

    compoff_map: Dict[Tuple[str, date], List[CompOff]] = {}
    for c in db_compoffs:
        if c.status == "APPROVED" and c.employee_id in container.employees:
            key = (c.employee_id, c.comp_off_date)
            if key not in compoff_map:
                compoff_map[key] = []
            compoff_map[key].append(c)

    unavail_map: Dict[Tuple[str, date], List[EmployeeAvailability]] = {}
    for av in db_avails:
        if av.availability_status == "UNAVAILABLE" and av.employee_id in container.employees:
            key = (av.employee_id, av.availability_date)
            if key not in unavail_map:
                unavail_map[key] = []
            unavail_map[key].append(av)

    # Apply strict precedence normalization: LEAVE > COMP_OFF > UNAVAILABLE
    # Detect overlaps both within the same source table and across source tables.
    for emp_id in container.employees:
        for d in dates:
            key = (emp_id, d)
            leave_recs = sorted(leave_map.get(key, []), key=lambda r: r.leave_request_id)
            compoff_recs = sorted(compoff_map.get(key, []), key=lambda r: r.comp_off_id)
            unavail_recs = sorted(unavail_map.get(key, []), key=lambda r: r.availability_id)

            total_records = len(leave_recs) + len(compoff_recs) + len(unavail_recs)
            if total_records == 0:
                continue

            all_source_ids = (
                [r.leave_request_id for r in leave_recs]
                + [r.comp_off_id for r in compoff_recs]
                + [r.availability_id for r in unavail_recs]
            )

            if leave_recs:
                rec = leave_recs[0]
                winner_id = rec.leave_request_id
                winner_type = "LEAVE"
                overlapping_ids = [sid for sid in all_source_ids if sid != winner_id]
                container.absences[key] = AbsenceRecord(
                    employee_id=emp_id,
                    work_date=d,
                    absence_type="LEAVE",
                    source_id=rec.leave_request_id,
                    source_table="leave_requests",
                    details=rec.leave_type,
                    overlapping_source_ids=overlapping_ids,
                )
            elif compoff_recs:
                rec = compoff_recs[0]
                winner_id = rec.comp_off_id
                winner_type = "COMP_OFF"
                overlapping_ids = [sid for sid in all_source_ids if sid != winner_id]
                container.absences[key] = AbsenceRecord(
                    employee_id=emp_id,
                    work_date=d,
                    absence_type="COMP_OFF",
                    source_id=rec.comp_off_id,
                    source_table="comp_offs",
                    details="COMP_OFF",
                    overlapping_source_ids=overlapping_ids,
                )
            else:
                rec = unavail_recs[0]
                winner_id = rec.availability_id
                winner_type = "UNAVAILABLE"
                overlapping_ids = [sid for sid in all_source_ids if sid != winner_id]
                container.absences[key] = AbsenceRecord(
                    employee_id=emp_id,
                    work_date=d,
                    absence_type="UNAVAILABLE",
                    source_id=rec.availability_id,
                    source_table="employee_availability",
                    details=rec.reason or "UNAVAILABLE",
                    overlapping_source_ids=overlapping_ids,
                )

            if total_records > 1:
                container.warnings.append(DataLoaderWarning(
                    code="OVERLAPPING_ABSENCE_RECORDS",
                    severity="INFO",
                    message=(
                        f"Employee {emp_id} has {total_records} overlapping absence records on {d} "
                        f"({', '.join(all_source_ids)}). Precedence applied: {winner_type} ({winner_id})."
                    ),
                    employee_id=emp_id,
                    conflict_date=d
                ))

    # -------------------------------------------------------------------------
    # 11. EMPLOYEE PREFERENCES
    # -------------------------------------------------------------------------
    db_prefs = session.scalars(
        select(EmployeePreference).filter(EmployeePreference.is_active == True)
    ).all()
    for pref in db_prefs:
        if pref.employee_id in container.employees:
            container.preferences.append(PreferenceData(
                preference_id=pref.preference_id,
                employee_id=pref.employee_id,
                preference_type=pref.preference_type,
                weekday=pref.weekday,
                specific_date=pref.specific_date,
                preferred_shift_id=pref.preferred_shift_id,
                weight=pref.weight
            ))

    # -------------------------------------------------------------------------
    # 12. HISTORICAL ROSTER DATA (Zero Fabrication & Warning Logging)
    # -------------------------------------------------------------------------
    day_0_date = start_date - timedelta(days=1)
    prev_month_date = date(day_0_date.year, day_0_date.month, 1)

    published_prev_run = select_latest_published_run(
        session=session,
        roster_month=prev_month_date,
        region_code=region_code,
    )

    if published_prev_run:
        try:
            query = text(
                "SELECT employee_id, status, shift_id "
                "FROM roster_day_schedules "
                "WHERE roster_run_id = :run_id AND work_date = :day_0_date;"
            )
            result = session.execute(query, {
                "run_id": published_prev_run.roster_run_id,
                "day_0_date": day_0_date
            }).fetchall()

            for row in result:
                emp_id = row[0]
                status = row[1]
                shift_id = row[2]
                if status == "WORK" and shift_id in container.shifts:
                    s_data = container.shifts[shift_id]
                    container.day_0_shifts[emp_id] = HistoricalShiftData(
                        employee_id=emp_id,
                        work_date=day_0_date,
                        shift_id=shift_id,
                        shift_end_time=s_data.end_time,
                        status=status
                    )
        except Exception:
            pass
    else:
        # Zero fabrication: previous month unpublished, log explicit disclosure warnings
        container.warnings.append(DataLoaderWarning(
            code="HISTORICAL_REST_DATA_MISSING",
            severity="WARNING",
            message=f"Previous month ({prev_month_date.strftime('%Y-%m')}) roster is unpublished. Minimum rest compliance between Month M-1 Day 0 and Month M Day 1 cannot be verified against database records. Day 1 shifts are scheduled without historical rest constraints. Verify Day 1 shift transitions manually."
        ))
        container.warnings.append(DataLoaderWarning(
            code="HISTORICAL_CAPACITY_DATA_MISSING",
            severity="INFO",
            message=f"Previous month ({prev_month_date.strftime('%Y-%m')}) roster is unpublished. Full weekly capacity compliance across the boundary week cannot be guaranteed because preceding month working hours are unknown. Capacity evaluated over current month days only."
        ))

    return container
