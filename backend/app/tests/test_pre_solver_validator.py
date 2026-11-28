"""Focused tests for the Pre-Solver Configuration Validator (Module 3 Step 3).

Covers all validation categories with valid, invalid, and boundary inputs:
1. Live database validation (December 2026 baseline).
2. Clean synthetic fixture & immutability check (no silent repairs).
3. Missing/unresolved weekly-off policies & quota boundaries.
4. Fixed weekly-off day mismatches, duplicates, leave & holiday collisions.
5. Overlapping effective-date records & adjacent date boundaries.
6. Coverage requirement bounds (min/max staff, required workload hours).
7. Employee capacity bounds & shift-hour feasibility warnings.
8. Shift duration, break duration, overnight shifts & rest matrix configuration.
9. Conflicting leave/comp-off/unavailability disclosures & absence validation.
10. Missing employee assignments & missing required scheduling configuration.
11. Invalid cross-references between loaded records.
"""

import calendar
from copy import deepcopy
from datetime import date, time
import os
import sys
import unittest

# Ensure backend root is on sys.path
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.solver.data_loader import (
    AbsenceRecord,
    AssignmentData,
    BrandData,
    CapacityData,
    CoverageRequirementData,
    DataLoaderWarning,
    EmployeeData,
    HistoricalShiftData,
    PodData,
    PreferenceData,
    ProcessData,
    PublicHolidayData,
    SchedulingInputData,
    ShiftData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    calculate_shift_durations,
    load_scheduling_data,
)
from app.solver.pre_solver_validator import (
    PreSolverValidationResult,
    validate_scheduling_data,
)


def build_valid_fixture(year: int = 2026, month: int = 12) -> SchedulingInputData:
    """Build an isolated, self-consistent SchedulingInputData fixture for unit testing."""
    _, last_day = calendar.monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)
    dates = [date(year, month, d) for d in range(1, last_day + 1)]

    s1_start, s1_end, s1_break = time(9, 0), time(18, 0), 60
    gross_m, net_m, net_h = calculate_shift_durations(s1_start, s1_end, s1_break)
    sh1 = ShiftData(
        shift_id="SH001",
        shift_code="GEN",
        shift_name="General",
        start_time=s1_start,
        end_time=s1_end,
        break_minutes=s1_break,
        gross_duration_minutes=gross_m,
        net_work_minutes=net_m,
        net_work_hours=net_h,
        is_active=True,
    )

    pod1 = PodData(pod_id="POD01", pod_code="P1", pod_name="Pod 1", lead_employee_id="E001")
    emp1 = EmployeeData(
        employee_id="E001",
        employee_code="EMP001",
        full_name="Test Employee",
        email="e001@datastraw.in",
        pod_id="POD01",
        daily_capacity_hours=8.0,
        weekly_capacity_hours=48.0,
    )
    brand1 = BrandData(
        brand_id="B001",
        brand_code="BR1",
        brand_name="Brand 1",
        staffing_type="SINGLE_PRIMARY",
        region_code="IN-MH",
        timezone="Asia/Kolkata",
        active=True,
    )
    proc1 = ProcessData(
        process_id="P001",
        process_code="CS",
        process_name="Customer Support",
        default_daily_hours=3.0,
        active=True,
    )
    cap1 = CapacityData(
        capacity_id="CAP001",
        employee_id="E001",
        max_hours_per_day=8.0,
        max_hours_per_week=48.0,
        min_rest_hours_between_shifts=11.0,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        is_fallback=False,
    )
    pol1 = WeeklyOffPolicyData(
        policy_id="WOP001",
        employee_id="E001",
        offs_per_week=1,
        policy_type="FLEXIBLE",
        fixed_weekdays=[],
        effective_from=date(2026, 1, 1),
        effective_to=None,
        is_configured=True,
    )
    asgn1 = AssignmentData(
        assignment_id="ASG001",
        employee_id="E001",
        brand_id="B001",
        process_id="P001",
        assignment_type="PRIMARY",
        is_backup=False,
        is_primary=True,
        priority=1,
        valid_from=date(2026, 1, 1),
        valid_to=None,
        is_active=True,
    )
    wr1 = WorkingRuleData(
        working_rule_id="WR001",
        brand_id="B001",
        process_id="P001",
        weekdays={0: True, 1: True, 2: True, 3: True, 4: True, 5: True, 6: False},
        public_holiday_policy="CLOSED",
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )
    cov1 = CoverageRequirementData(
        coverage_requirement_id="COV001",
        brand_id="B001",
        process_id="P001",
        minimum_staff=1,
        maximum_staff=1,
        required_hours_per_employee=3.0,
        required_minutes_per_employee=180,
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )

    container = SchedulingInputData(
        year=year,
        month=month,
        start_date=start_date,
        end_date=end_date,
        dates=dates,
        employees={"E001": emp1},
        pods={"POD01": pod1},
        brands={"B001": brand1},
        processes={"P001": proc1},
        shifts={"SH001": sh1},
        capacities={"E001": cap1},
        weekly_off_policies={"E001": pol1},
        assignments=[asgn1],
        working_rules={("B001", "P001"): [wr1]},
        coverage_requirements={("B001", "P001"): [cov1]},
        rest_matrix={("SH001", "SH001"): calculate_rest_hours_between_shifts(sh1, sh1)},
        eligible_brand_processes={"E001": {("B001", "P001")}},
        role_is_backup={("E001", "B001", "P001"): False},
    )

    for d in dates:
        container.daily_eligibility[("E001", d)] = {("B001", "P001")}
        if d.weekday() != 6:
            container.operating_processes[d] = {("B001", "P001")}
        else:
            container.operating_processes[d] = set()
        container.daily_coverage[("B001", "P001", d)] = (1, 1, 3.0)

    return container


class TestPreSolverValidator(unittest.TestCase):
    """Comprehensive unit and integration tests for PreSolverValidator."""

    def test_01_live_database_december_2026_valid(self):
        """Live database December 2026 input must pass validation with zero blocking errors."""
        engine = create_engine(settings.get_database_url())
        try:
            with Session(engine) as session:
                data = load_scheduling_data(session, year=2026, month=12, region_code="IN-MH")
        finally:
            engine.dispose()

        result = validate_scheduling_data(data)
        self.assertIsInstance(result, PreSolverValidationResult)
        self.assertTrue(result.is_valid, f"Unexpected blocking errors: {result.blocking_errors}")
        self.assertTrue(result.can_solve)
        self.assertEqual(len(result.blocking_errors), 0)

        # Historical missing disclosures should still be surfaced as non-blocking warnings
        self.assertIn("HISTORICAL_REST_DATA_MISSING", result.warning_codes)
        self.assertIn("HISTORICAL_CAPACITY_DATA_MISSING", result.warning_codes)

    def test_02_clean_synthetic_fixture_valid_and_no_mutation(self):
        """A clean fixture passes with zero issues and input structures remain unmutated."""
        data = build_valid_fixture()
        snapshot = deepcopy(data)

        result = validate_scheduling_data(data)
        self.assertTrue(result.is_valid)
        self.assertTrue(result.can_solve)
        self.assertEqual(len(result.issues), 0)
        self.assertEqual(data, snapshot)

    def test_03_missing_and_unresolved_weekly_off_policies(self):
        """Detect missing, unconfigured, invalid policy types, and quota boundary errors."""
        # Missing from weekly_off_policies + tracked in unresolved_policy_employees
        data = build_valid_fixture()
        del data.weekly_off_policies["E001"]
        data.unresolved_policy_employees.add("E001")
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("MISSING_WEEKLY_OFF_POLICY", res.error_codes)
        issue = res.get_issues_by_code("MISSING_WEEKLY_OFF_POLICY")[0]
        self.assertEqual(issue.employee_id, "E001")
        self.assertTrue(issue.is_blocking)

        # is_configured = False
        data = build_valid_fixture()
        data.weekly_off_policies["E001"].is_configured = False
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("MISSING_WEEKLY_OFF_POLICY", res.error_codes)

        # Unsupported policy_type
        data = build_valid_fixture()
        data.weekly_off_policies["E001"].policy_type = "ROTATIONAL"
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_WEEKLY_OFF_POLICY_TYPE", res.error_codes)

        # Valid boundary quotas: 0 and 7 for FLEXIBLE
        for valid_quota in (0, 7):
            data = build_valid_fixture()
            data.weekly_off_policies["E001"].offs_per_week = valid_quota
            res = validate_scheduling_data(data)
            self.assertTrue(res.is_valid, f"Quota {valid_quota} should be valid")

        # Invalid quotas: -1 and 8
        for bad_quota in (-1, 8):
            data = build_valid_fixture()
            data.weekly_off_policies["E001"].offs_per_week = bad_quota
            res = validate_scheduling_data(data)
            self.assertFalse(res.is_valid)
            self.assertIn("INVALID_WEEKLY_OFF_QUOTA", res.error_codes)

        # Partial effective coverage + unexpected fixed weekdays on FLEXIBLE -> non-blocking warnings
        data = build_valid_fixture()
        data.weekly_off_policies["E001"].effective_from = date(2026, 12, 10)
        data.weekly_off_policies["E001"].fixed_weekdays = [6]
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("PARTIAL_WEEKLY_OFF_POLICY_COVERAGE", res.warning_codes)
        self.assertIn("UNEXPECTED_FIXED_DAYS_ON_FLEXIBLE_POLICY", res.warning_codes)

    def test_04_fixed_weekly_off_mismatches_duplicates_and_collisions(self):
        """Detect fixed-day mismatches, duplicates, out-of-range days, and leave/holiday overlaps."""
        # Count mismatch: offs_per_week=1, 2 fixed days
        data = build_valid_fixture()
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            policy_id="WOP001",
            employee_id="E001",
            offs_per_week=1,
            policy_type="FIXED",
            fixed_weekdays=[5, 6],
            effective_from=date(2026, 1, 1),
            effective_to=None,
            is_configured=True,
        )
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("POLICY_MISMATCH_FIXED_DAYS_COUNT", res.error_codes)

        # Count mismatch: offs_per_week=2, 1 fixed day
        data = build_valid_fixture()
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            policy_id="WOP001",
            employee_id="E001",
            offs_per_week=2,
            policy_type="FIXED",
            fixed_weekdays=[6],
            effective_from=date(2026, 1, 1),
            effective_to=None,
            is_configured=True,
        )
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("POLICY_MISMATCH_FIXED_DAYS_COUNT", res.error_codes)

        # Duplicate fixed weekdays: offs_per_week=2, fixed_weekdays=[6, 6]
        data = build_valid_fixture()
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            policy_id="WOP001",
            employee_id="E001",
            offs_per_week=2,
            policy_type="FIXED",
            fixed_weekdays=[6, 6],
            effective_from=date(2026, 1, 1),
            effective_to=None,
            is_configured=True,
        )
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("DUPLICATE_FIXED_WEEKLY_OFF_DAYS", res.error_codes)

        # Out-of-range weekday: 7
        data = build_valid_fixture()
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            policy_id="WOP001",
            employee_id="E001",
            offs_per_week=1,
            policy_type="FIXED",
            fixed_weekdays=[7],
            effective_from=date(2026, 1, 1),
            effective_to=None,
            is_configured=True,
        )
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_FIXED_WEEKLY_OFF_WEEKDAY", res.error_codes)

        # Valid FIXED Friday (4): collides with Absence on Dec 11 and Public Holiday on Dec 25
        data = build_valid_fixture()
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            policy_id="WOP001",
            employee_id="E001",
            offs_per_week=1,
            policy_type="FIXED",
            fixed_weekdays=[4],  # Fridays in Dec 2026: 4, 11, 18, 25
            effective_from=date(2026, 1, 1),
            effective_to=None,
            is_configured=True,
        )
        data.public_holidays[date(2026, 12, 25)] = PublicHolidayData(
            holiday_id="H001",
            holiday_name="Christmas",
            holiday_date=date(2026, 12, 25),
            region_code="IN-MH",
        )
        data.absences[("E001", date(2026, 12, 11))] = AbsenceRecord(
            employee_id="E001",
            work_date=date(2026, 12, 11),
            absence_type="LEAVE",
            source_id="LR001",
            source_table="leave_requests",
        )
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        leave_issues = res.get_issues_by_code("FIXED_OFF_CONCURRENT_WITH_LEAVE")
        self.assertEqual(len(leave_issues), 1)
        self.assertEqual(leave_issues[0].conflict_date, date(2026, 12, 11))
        self.assertFalse(leave_issues[0].is_blocking)

        hol_issues = res.get_issues_by_code("UNRESOLVED_HOLIDAY_ON_FIXED_OFF")
        self.assertEqual(len(hol_issues), 1)
        self.assertEqual(hol_issues[0].conflict_date, date(2026, 12, 25))
        self.assertFalse(hol_issues[0].is_blocking)

    def test_05_overlapping_effective_dates_and_adjacent_boundaries(self):
        """Adjacent intervals must pass; inclusive 1-day or range overlaps must block."""
        # Adjacent non-overlapping intervals (Dec 1..15 and Dec 16..31) -> VALID
        data = build_valid_fixture()
        data.assignments = [
            AssignmentData("ASG1", "E001", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 12, 1), date(2026, 12, 15), True),
            AssignmentData("ASG2", "E001", "B001", "P001", "BACKUP", True, False, 1, date(2026, 12, 16), date(2026, 12, 31), True),
        ]
        data.working_rules[("B001", "P001")] = [
            WorkingRuleData("WR1", "B001", "P001", {i: True for i in range(7)}, "CLOSED", date(2026, 12, 1), date(2026, 12, 15)),
            WorkingRuleData("WR2", "B001", "P001", {i: True for i in range(7)}, "CLOSED", date(2026, 12, 16), date(2026, 12, 31)),
        ]
        data.coverage_requirements[("B001", "P001")] = [
            CoverageRequirementData("COV1", "B001", "P001", 1, 1, 3.0, 180, date(2026, 12, 1), date(2026, 12, 15)),
            CoverageRequirementData("COV2", "B001", "P001", 1, 1, 3.0, 180, date(2026, 12, 16), date(2026, 12, 31)),
        ]
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid, f"Adjacent intervals should be valid: {res.blocking_errors}")

        # 1-day inclusive overlap on Dec 15 across assignments, rules, and coverage -> BLOCKING
        data = build_valid_fixture()
        data.assignments = [
            AssignmentData("ASG1", "E001", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 12, 1), date(2026, 12, 15), True),
            AssignmentData("ASG2", "E001", "B001", "P001", "BACKUP", True, False, 1, date(2026, 12, 15), date(2026, 12, 31), True),
        ]
        data.working_rules[("B001", "P001")] = [
            WorkingRuleData("WR1", "B001", "P001", {i: True for i in range(7)}, "CLOSED", date(2026, 12, 1), date(2026, 12, 15)),
            WorkingRuleData("WR2", "B001", "P001", {i: True for i in range(7)}, "CLOSED", date(2026, 12, 15), date(2026, 12, 31)),
        ]
        data.coverage_requirements[("B001", "P001")] = [
            CoverageRequirementData("COV1", "B001", "P001", 1, 1, 3.0, 180, date(2026, 12, 1), date(2026, 12, 15)),
            CoverageRequirementData("COV2", "B001", "P001", 1, 1, 3.0, 180, date(2026, 12, 15), date(2026, 12, 31)),
        ]
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("OVERLAPPING_EMPLOYEE_ASSIGNMENT", res.error_codes)
        self.assertIn("OVERLAPPING_WORKING_RULES", res.error_codes)
        self.assertIn("OVERLAPPING_COVERAGE_REQUIREMENTS", res.error_codes)
        self.assertEqual(res.get_issues_by_code("OVERLAPPING_EMPLOYEE_ASSIGNMENT")[0].conflict_date, date(2026, 12, 15))

        # Inverted effective range
        data = build_valid_fixture()
        data.working_rules[("B001", "P001")][0].effective_from = date(2026, 12, 20)
        data.working_rules[("B001", "P001")][0].effective_to = date(2026, 12, 10)
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_EFFECTIVE_DATE_RANGE", res.error_codes)

    def test_06_coverage_values_and_boundaries(self):
        """Validate minimum_staff, maximum_staff, and required_hours_per_employee."""
        # Valid boundaries: min=0, max=0; min=1, max=None; required=8.0 (exact match to 8h shift)
        for min_s, max_s, hrs in [(0, 0, 3.0), (1, None, 8.0)]:
            data = build_valid_fixture()
            cov = data.coverage_requirements[("B001", "P001")][0]
            cov.minimum_staff = min_s
            cov.maximum_staff = max_s
            cov.required_hours_per_employee = hrs
            cov.required_minutes_per_employee = int(round(hrs * 60))
            res = validate_scheduling_data(data)
            self.assertTrue(res.is_valid, f"Boundary ({min_s}, {max_s}, {hrs}) failed: {res.blocking_errors}")

        # Negative minimum_staff
        data = build_valid_fixture()
        data.coverage_requirements[("B001", "P001")][0].minimum_staff = -1
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_COVERAGE_MINIMUM", res.error_codes)

        # Negative maximum_staff
        data = build_valid_fixture()
        data.coverage_requirements[("B001", "P001")][0].maximum_staff = -2
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_COVERAGE_MAXIMUM", res.error_codes)

        # minimum_staff > maximum_staff
        data = build_valid_fixture()
        cov = data.coverage_requirements[("B001", "P001")][0]
        cov.minimum_staff = 3
        cov.maximum_staff = 2
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("COVERAGE_MIN_EXCEEDS_MAX", res.error_codes)

        # Invalid required_hours_per_employee (0 or > 24)
        for bad_hrs in (0.0, -1.0, 25.0):
            data = build_valid_fixture()
            cov = data.coverage_requirements[("B001", "P001")][0]
            cov.required_hours_per_employee = bad_hrs
            cov.required_minutes_per_employee = int(round(bad_hrs * 60))
            res = validate_scheduling_data(data)
            self.assertFalse(res.is_valid)
            self.assertIn("INVALID_COVERAGE_HOURS", res.error_codes)

        # Required hours exceed max active shift net minutes (9h > 8h SH001)
        data = build_valid_fixture()
        cov = data.coverage_requirements[("B001", "P001")][0]
        cov.required_hours_per_employee = 9.0
        cov.required_minutes_per_employee = 540
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("COVERAGE_HOURS_EXCEED_MAX_SHIFT", res.error_codes)

    def test_07_employee_capacity_validation_and_boundaries(self):
        """Detect missing, fallback, invalid capacities, and non-blocking low-daily warnings."""
        # Missing capacity
        data = build_valid_fixture()
        del data.capacities["E001"]
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("MISSING_EMPLOYEE_CAPACITY", res.error_codes)

        # Fallback capacity
        data = build_valid_fixture()
        data.capacities["E001"].is_fallback = True
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("UNRESOLVED_FALLBACK_CAPACITY", res.error_codes)

        # Valid boundary: 24h day, 168h week
        data = build_valid_fixture()
        data.capacities["E001"].max_hours_per_day = 24.0
        data.capacities["E001"].max_hours_per_week = 168.0
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)

        # Invalid daily hours (0, 25)
        for bad_day in (0.0, 25.0):
            data = build_valid_fixture()
            data.capacities["E001"].max_hours_per_day = bad_day
            res = validate_scheduling_data(data)
            self.assertFalse(res.is_valid)
            self.assertIn("INVALID_EMPLOYEE_CAPACITY", res.error_codes)

        # Invalid weekly hours (0, 170, or weekly < daily)
        for bad_week in (0.0, 170.0, 6.0):
            data = build_valid_fixture()
            data.capacities["E001"].max_hours_per_week = bad_week
            res = validate_scheduling_data(data)
            self.assertFalse(res.is_valid)
            self.assertIn("INVALID_EMPLOYEE_CAPACITY", res.error_codes)

        # Non-blocking warning: max_hours_per_day < shortest active shift net hours
        data = build_valid_fixture()
        data.capacities["E001"].max_hours_per_day = 5.0
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("CAPACITY_BELOW_MIN_SHIFT_HOURS", res.warning_codes)

    def test_08_shift_duration_break_and_rest_configuration(self):
        """Validate shift gross/net/break durations, overnight shifts, and rest thresholds."""
        # Valid overnight shift boundary (22:00 -> 06:00, 480m gross, 60m break, 420m net)
        data = build_valid_fixture()
        gross_m, net_m, net_h = calculate_shift_durations(time(22, 0), time(6, 0), 60)
        sh_night = ShiftData("SH_NIGHT", "NIGHT", "Night", time(22, 0), time(6, 0), 60, gross_m, net_m, net_h, True)
        data.shifts["SH_NIGHT"] = sh_night
        for s1 in data.shifts.values():
            for s2 in data.shifts.values():
                data.rest_matrix[(s1.shift_id, s2.shift_id)] = calculate_rest_hours_between_shifts(s1, s2)
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid, f"Overnight shift should pass: {res.blocking_errors}")

        # Zero-duration shift (start == end)
        data = build_valid_fixture()
        data.shifts["SH001"].end_time = data.shifts["SH001"].start_time
        data.shifts["SH001"].gross_duration_minutes = 0
        data.shifts["SH001"].net_work_minutes = 0
        data.shifts["SH001"].net_work_hours = 0.0
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_SHIFT_DURATION", res.error_codes)

        # Negative break duration & break >= gross duration
        for bad_break in (-5, 540, 600):
            data = build_valid_fixture()
            data.shifts["SH001"].break_minutes = bad_break
            res = validate_scheduling_data(data)
            self.assertFalse(res.is_valid)
            self.assertIn("INVALID_SHIFT_BREAK_DURATION", res.error_codes)

        # Missing rest matrix entry
        data = build_valid_fixture()
        del data.rest_matrix[("SH001", "SH001")]
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("MISSING_REST_MATRIX_ENTRY", res.error_codes)

        # Negative rest matrix entry
        data = build_valid_fixture()
        data.rest_matrix[("SH001", "SH001")] = -1.0
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_REST_CONFIGURATION", res.error_codes)

        # Invalid employee rest threshold (< 0 or > 24)
        for bad_rest in (-1.0, 25.0):
            data = build_valid_fixture()
            data.capacities["E001"].min_rest_hours_between_shifts = bad_rest
            res = validate_scheduling_data(data)
            self.assertFalse(res.is_valid)
            self.assertIn("INVALID_REST_CONFIGURATION", res.error_codes)

        # Restrictive rest threshold (> max possible 15h rest on SH001->SH001) -> non-blocking warning
        data = build_valid_fixture()
        data.capacities["E001"].min_rest_hours_between_shifts = 20.0
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("RESTRICTIVE_REST_CONFIGURATION", res.warning_codes)

    def test_09_conflicting_absences_and_absence_validation(self):
        """Propagate overlapping absence records as non-blocking warnings and flag bad records."""
        data = build_valid_fixture()
        data.warnings.append(
            DataLoaderWarning(
                code="OVERLAPPING_ABSENCE_RECORDS",
                severity="INFO",
                message="Employee E001 has overlapping absence records on 2026-12-10. Precedence applied: LEAVE.",
                employee_id="E001",
                conflict_date=date(2026, 12, 10),
            )
        )
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("OVERLAPPING_ABSENCE_RECORDS", res.warning_codes)
        overlap_issue = res.get_issues_by_code("OVERLAPPING_ABSENCE_RECORDS")[0]
        self.assertEqual(overlap_issue.employee_id, "E001")
        self.assertEqual(overlap_issue.conflict_date, date(2026, 12, 10))
        self.assertFalse(overlap_issue.is_blocking)

        # Unsupported absence_type -> blocking error
        data = build_valid_fixture()
        data.absences[("E001", date(2026, 12, 10))] = AbsenceRecord(
            employee_id="E001",
            work_date=date(2026, 12, 10),
            absence_type="SABBATICAL",
            source_id="ABS999",
            source_table="unknown",
        )
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_ABSENCE_TYPE", res.error_codes)

        # Out-of-period absence date -> non-blocking warning
        data = build_valid_fixture()
        data.absences[("E001", date(2026, 11, 30))] = AbsenceRecord(
            employee_id="E001",
            work_date=date(2026, 11, 30),
            absence_type="LEAVE",
            source_id="LR999",
            source_table="leave_requests",
        )
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("OUT_OF_PERIOD_ABSENCE_DATE", res.warning_codes)

    def test_10_missing_assignments_and_required_configuration(self):
        """Detect missing assignments, missing master collections, and rule/coverage gaps."""
        # Empty master collections / invalid period
        data = build_valid_fixture()
        data.start_date = date(2026, 12, 31)
        data.end_date = date(2026, 12, 1)
        self.assertIn("INVALID_PLANNING_PERIOD", validate_scheduling_data(data).error_codes)

        data = build_valid_fixture()
        data.employees.clear()
        self.assertIn("NO_ACTIVE_EMPLOYEES", validate_scheduling_data(data).error_codes)

        data = build_valid_fixture()
        data.brands.clear()
        self.assertIn("NO_ACTIVE_BRANDS", validate_scheduling_data(data).error_codes)

        data = build_valid_fixture()
        data.processes.clear()
        self.assertIn("NO_ACTIVE_PROCESSES", validate_scheduling_data(data).error_codes)

        data = build_valid_fixture()
        data.shifts.clear()
        self.assertIn("NO_ACTIVE_SHIFTS", validate_scheduling_data(data).error_codes)

        data = build_valid_fixture()
        data.assignments.clear()
        data.eligible_brand_processes.clear()
        data.daily_eligibility.clear()
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("NO_ACTIVE_ASSIGNMENTS", res.error_codes)
        self.assertIn("EMPLOYEE_MISSING_ASSIGNMENTS", res.warning_codes)
        self.assertIn("PROCESS_NO_ELIGIBLE_EMPLOYEES", res.warning_codes)

        # Working rule without coverage requirement
        data = build_valid_fixture()
        data.coverage_requirements.clear()
        data.daily_coverage.clear()
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("MISSING_COVERAGE_REQUIREMENT", res.error_codes)
        self.assertIn("MISSING_COVERAGE_FOR_OPERATING_DATE", res.error_codes)

        # Coverage requirement without working rule
        data = build_valid_fixture()
        data.working_rules.clear()
        data.operating_processes = {d: set() for d in data.dates}
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("MISSING_WORKING_RULE", res.error_codes)

        # Assignment referencing brand/process with neither working rule nor coverage
        data = build_valid_fixture()
        data.brands["B002"] = BrandData("B002", "BR2", "Brand 2", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
        data.assignments.append(
            AssignmentData("ASG002", "E001", "B002", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True)
        )
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("ASSIGNMENT_MISSING_PROCESS_CONFIG", res.warning_codes)

    def test_11_invalid_references_between_loaded_records(self):
        """Detect invalid employee/pod/brand/process/shift references across structures."""
        # Invalid employee pod_id
        data = build_valid_fixture()
        data.employees["E001"].pod_id = "POD_MISSING"
        self.assertIn("INVALID_POD_REFERENCE", validate_scheduling_data(data).error_codes)

        # Inactive/missing pod lead -> non-blocking warning
        data = build_valid_fixture()
        data.pods["POD01"].lead_employee_id = "E999"
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("INVALID_POD_LEAD_REFERENCE", res.warning_codes)

        # Invalid assignment brand/process/type
        data = build_valid_fixture()
        data.assignments.append(
            AssignmentData("ASG_BAD", "E999", "B999", "P999", "CONTRACTOR", False, False, 1, date(2026, 1, 1), None, True)
        )
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_ASSIGNMENT_REFERENCE", res.error_codes)
        self.assertIn("INVALID_ASSIGNMENT_TYPE", res.error_codes)

        # Invalid working rule reference & holiday policy
        data = build_valid_fixture()
        data.working_rules[("B999", "P001")] = [
            WorkingRuleData("WR_BAD", "B999", "P001", {i: True for i in range(7)}, "INVALID_POL", date(2026, 1, 1), None)
        ]
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_WORKING_RULE_REFERENCE", res.error_codes)
        self.assertIn("INVALID_HOLIDAY_POLICY", res.error_codes)

        # Invalid coverage reference
        data = build_valid_fixture()
        data.coverage_requirements[("B999", "P001")] = [
            CoverageRequirementData("COV_BAD", "B999", "P001", 1, 1, 3.0, 180, date(2026, 1, 1), None)
        ]
        self.assertIn("INVALID_COVERAGE_REFERENCE", validate_scheduling_data(data).error_codes)

        # Invalid preference shift reference (non-blocking) vs invalid preference employee (blocking)
        data = build_valid_fixture()
        data.preferences.append(PreferenceData("PREF1", "E001", "PREFERRED_SHIFT", None, None, "SH_MISSING", 5))
        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid)
        self.assertIn("INVALID_PREFERENCE_SHIFT_REFERENCE", res.warning_codes)

        data.preferences.append(PreferenceData("PREF2", "E999", "PREFERRED_OFF", 4, None, None, 5))
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_PREFERENCE_REFERENCE", res.error_codes)

        # Invalid Day 0 historical shift reference
        data = build_valid_fixture()
        data.day_0_shifts["E001"] = HistoricalShiftData("E001", date(2026, 11, 30), "SH_MISSING", time(18, 0), "WORK")
        self.assertIn("INVALID_HISTORICAL_SHIFT_REFERENCE", validate_scheduling_data(data).error_codes)

    def test_12_effective_dated_non_overlapping_and_gap_capacity_policy(self):
        """Support contiguous non-overlapping capacity/policy splits and reject mid-month gaps."""
        # Valid contiguous split: Dec 1-15 (8h FLEXIBLE) + Dec 16-31 (7h FIXED Friday)
        data = build_valid_fixture()
        cap1 = CapacityData("CAP1", "E001", 8.0, 48.0, 11.0, date(2026, 12, 1), date(2026, 12, 15))
        cap2 = CapacityData("CAP2", "E001", 7.0, 42.0, 11.0, date(2026, 12, 16), date(2026, 12, 31))
        pol1 = WeeklyOffPolicyData("WOP1", "E001", 1, "FLEXIBLE", [], date(2026, 12, 1), date(2026, 12, 15), True)
        pol2 = WeeklyOffPolicyData("WOP2", "E001", 1, "FIXED", [4], date(2026, 12, 16), date(2026, 12, 31), True)

        data.capacities.clear()
        data.weekly_off_policies.clear()
        data.capacity_records["E001"] = [cap1, cap2]
        data.weekly_off_policy_records["E001"] = [pol1, pol2]
        for d in data.dates:
            data.daily_capacity[("E001", d)] = cap1 if d.day <= 15 else cap2
            data.daily_weekly_off_policy[("E001", d)] = pol1 if d.day <= 15 else pol2
        data.public_holidays[date(2026, 12, 25)] = PublicHolidayData("H001", "Christmas", date(2026, 12, 25), "IN-MH")

        res = validate_scheduling_data(data)
        self.assertTrue(res.is_valid, f"Contiguous split should be valid: {res.blocking_errors}")
        self.assertEqual(data.get_capacity("E001", date(2026, 12, 10)).max_hours_per_day, 8.0)
        self.assertEqual(data.get_capacity("E001", date(2026, 12, 20)).max_hours_per_day, 7.0)
        # Only Dec 25 falls in the FIXED Friday window (Dec 16-31), not Dec 4 or Dec 11
        hol_issues = res.get_issues_by_code("UNRESOLVED_HOLIDAY_ON_FIXED_OFF")
        self.assertEqual([h.conflict_date for h in hol_issues], [date(2026, 12, 25)])

        # Gap between multiple records (Dec 1-10 and Dec 16-31 -> Dec 11-15 uncovered) -> BLOCKING
        data = build_valid_fixture()
        data.capacities.clear()
        data.weekly_off_policies.clear()
        data.capacity_records["E001"] = [
            CapacityData("CAP1", "E001", 8.0, 48.0, 11.0, date(2026, 12, 1), date(2026, 12, 10)),
            CapacityData("CAP2", "E001", 7.0, 42.0, 11.0, date(2026, 12, 16), date(2026, 12, 31)),
        ]
        data.weekly_off_policy_records["E001"] = [
            WeeklyOffPolicyData("WOP1", "E001", 1, "FLEXIBLE", [], date(2026, 12, 1), date(2026, 12, 10), True),
            WeeklyOffPolicyData("WOP2", "E001", 1, "FLEXIBLE", [], date(2026, 12, 16), date(2026, 12, 31), True),
        ]
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INCOMPLETE_CAPACITY_DATE_COVERAGE", res.error_codes)
        self.assertIn("INCOMPLETE_WEEKLY_OFF_POLICY_COVERAGE", res.error_codes)

    def test_13_overlapping_capacity_and_policy_records_blocking(self):
        """Reject overlapping capacity/weekly-off records and guard against single-entry ambiguity."""
        data = build_valid_fixture()
        data.capacities.clear()
        data.weekly_off_policies.clear()
        data.capacity_records["E001"] = [
            CapacityData("CAP1", "E001", 8.0, 48.0, 11.0, date(2026, 12, 1), date(2026, 12, 20)),
            CapacityData("CAP2", "E001", 6.0, 36.0, 11.0, date(2026, 12, 15), date(2026, 12, 31)),
        ]
        data.weekly_off_policy_records["E001"] = [
            WeeklyOffPolicyData("WOP1", "E001", 1, "FLEXIBLE", [], date(2026, 12, 1), date(2026, 12, 20), True),
            WeeklyOffPolicyData("WOP2", "E001", 2, "FLEXIBLE", [], date(2026, 12, 15), date(2026, 12, 31), True),
        ]
        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("OVERLAPPING_EMPLOYEE_CAPACITY", res.error_codes)
        self.assertIn("OVERLAPPING_WEEKLY_OFF_POLICIES", res.error_codes)
        self.assertNotIn("MISSING_EMPLOYEE_CAPACITY", res.error_codes)
        self.assertNotIn("MISSING_WEEKLY_OFF_POLICY", res.error_codes)

        # If single-entry dict is left populated alongside multiple records, flag ambiguity
        data_ambig = build_valid_fixture()
        data_ambig.capacity_records["E001"] = [
            CapacityData("CAP1", "E001", 8.0, 48.0, 11.0, date(2026, 12, 1), date(2026, 12, 15)),
            CapacityData("CAP2", "E001", 7.0, 42.0, 11.0, date(2026, 12, 16), date(2026, 12, 31)),
        ]
        data_ambig.weekly_off_policy_records["E001"] = [
            WeeklyOffPolicyData("WOP1", "E001", 1, "FLEXIBLE", [], date(2026, 12, 1), date(2026, 12, 15), True),
            WeeklyOffPolicyData("WOP2", "E001", 1, "FLEXIBLE", [], date(2026, 12, 16), date(2026, 12, 31), True),
        ]
        res_ambig = validate_scheduling_data(data_ambig)
        self.assertFalse(res_ambig.is_valid)
        self.assertIn("AMBIGUOUS_SINGLE_CAPACITY_MAPPING", res_ambig.error_codes)
        self.assertIn("AMBIGUOUS_SINGLE_POLICY_MAPPING", res_ambig.error_codes)

    def test_14_invalid_assignments_and_within_table_overlapping_absences(self):
        """Report diagnostics from invalid_assignments and AbsenceRecord.overlapping_source_ids."""
        data = build_valid_fixture()
        data.invalid_assignments.append(
            AssignmentData("ASG_INV_1", "E001", "B_MISSING", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True)
        )
        data.absences[("E001", date(2026, 12, 14))] = AbsenceRecord(
            employee_id="E001",
            work_date=date(2026, 12, 14),
            absence_type="LEAVE",
            source_id="LR001",
            source_table="leave_requests",
            overlapping_source_ids=["LR002"],
        )
        # Also include matching warning to verify deduplication
        data.warnings.append(
            DataLoaderWarning(
                code="OVERLAPPING_ABSENCE_RECORDS",
                severity="INFO",
                message="Employee E001 has 2 overlapping absence records on 2026-12-14.",
                employee_id="E001",
                conflict_date=date(2026, 12, 14),
            )
        )

        res = validate_scheduling_data(data)
        self.assertFalse(res.is_valid)
        self.assertIn("INVALID_ASSIGNMENT_REFERENCE", res.error_codes)
        inv_issue = res.get_issues_by_code("INVALID_ASSIGNMENT_REFERENCE")[0]
        self.assertEqual(inv_issue.brand_id, "B_MISSING")
        self.assertEqual(inv_issue.details["assignment_id"], "ASG_INV_1")

        overlap_issues = res.get_issues_by_code("OVERLAPPING_ABSENCE_RECORDS")
        self.assertEqual(len(overlap_issues), 1)
        self.assertFalse(overlap_issues[0].is_blocking)
        self.assertEqual(overlap_issues[0].conflict_date, date(2026, 12, 14))

    def test_15_partial_week_h6_capacity_consistency(self):
        """1-day partial weeks at 48h/wk must NOT emit false sub-shift warnings; genuine <min_shift weekly caps must warn."""
        # 1. Valid 1-day partial week (Nov 30, 48h/wk vs 7h MORNING shift): zero capacity warnings
        data_1d = build_valid_fixture(2026, 11)
        data_1d.dates = [date(2026, 11, 30)]
        data_1d.start_date = data_1d.dates[0]
        data_1d.end_date = data_1d.dates[0]
        g_m, n_m, n_h = calculate_shift_durations(time(8, 0), time(16, 0), 60)
        sh_m = ShiftData("SH_M", "MORNING", "Morning", time(8, 0), time(16, 0), 60, g_m, n_m, n_h, True)
        data_1d.shifts = {"SH_M": sh_m}
        data_1d.rest_matrix = {("SH_M", "SH_M"): calculate_rest_hours_between_shifts(sh_m, sh_m)}
        res_1d = validate_scheduling_data(data_1d)
        self.assertTrue(res_1d.is_valid)
        self.assertNotIn("CAPACITY_BELOW_MIN_SHIFT_HOURS", res_1d.warning_codes)
        self.assertNotIn("WEEKLY_CAPACITY_BELOW_MIN_SHIFT_HOURS", res_1d.warning_codes)

        # 2. Genuine restrictive weekly capacity (6.0h/wk < 7.0h MORNING shift) emits WEEKLY_CAPACITY_BELOW_MIN_SHIFT_HOURS
        data_low_wk = build_valid_fixture(2026, 12)
        data_low_wk.shifts = {"SH_M": sh_m}
        data_low_wk.rest_matrix = {("SH_M", "SH_M"): calculate_rest_hours_between_shifts(sh_m, sh_m)}
        data_low_wk.capacities["E001"].max_hours_per_day = 6.0
        data_low_wk.capacities["E001"].max_hours_per_week = 6.0
        data_low_wk.capacity_records["E001"] = [data_low_wk.capacities["E001"]]
        for d in data_low_wk.dates:
            data_low_wk.daily_capacity[("E001", d)] = data_low_wk.capacities["E001"]
        res_low_wk = validate_scheduling_data(data_low_wk)
        self.assertTrue(res_low_wk.is_valid)
        self.assertIn("WEEKLY_CAPACITY_BELOW_MIN_SHIFT_HOURS", res_low_wk.warning_codes)


if __name__ == "__main__":
    unittest.main(verbosity=2)

