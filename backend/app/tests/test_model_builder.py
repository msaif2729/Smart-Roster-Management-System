"""Focused tests for the CP-SAT Model Builder (Module 3 Step 4).

Verifies variable creation, H1-H12 hard constraints, bidirectional brand caps,
partial-week & mid-week capacity proration, unified weekly-off entitlement ledger,
manager-pending holiday rollover, Day 0 historical rest boundaries, Strict vs.
Diagnostic coverage modes, and CpModel.Validate() across synthetic fixtures and
live PostgreSQL December 2026 inputs.
"""

from datetime import date, time
import os
import sys
import unittest

from ortools.sat.python import cp_model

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
    EmployeeData,
    HistoricalShiftData,
    ProcessData,
    PublicHolidayData,
    ShiftData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    calculate_shift_durations,
    load_scheduling_data,
)
from app.solver.model_builder import (
    BuiltRosterModel,
    ModelConfig,
    PreSolverValidationError,
    PriorMonthEmployeeContext,
    build_roster_model,
)
from app.tests.test_pre_solver_validator import build_valid_fixture


def _check_feasibility(built: BuiltRosterModel):
    """Run a single lightweight CpSolver feasibility check on a small unit-test CpModel."""
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    status = solver.Solve(built.model)
    return status, solver


def _build_single_emp_feasible_fixture(req_hours: float = 3.0):
    """Build a 1-employee fixture whose operating days fit partial-week caps and offs."""
    data = build_valid_fixture()
    data.coverage_requirements[("B001", "P001")][0].required_hours_per_employee = req_hours
    data.coverage_requirements[("B001", "P001")][0].required_minutes_per_employee = int(round(req_hours * 60))
    for d in data.dates:
        # Close Sundays and Dec 31 so 1 employee can satisfy W49 (<=41.15h) and W53 (<=27.43h + 1 off)
        if d.weekday() == 6 or d == date(2026, 12, 31):
            data.operating_processes[d] = set()
        else:
            data.daily_coverage[("B001", "P001", d)] = (1, 1, req_hours)
    return data


def _add_second_brand_to_fixture(data, req_hours_b1: float = 3.0, req_hours_b2: float = 3.0, min_staff: int = 1):
    """Helper to add Brand B002/P001 alongside B001/P001 for multi-brand tests."""
    data.brands["B002"] = BrandData("B002", "BR2", "Brand 2", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
    data.assignments.append(
        AssignmentData("ASG002", "E001", "B002", "P001", "BACKUP", True, False, 2, date(2026, 1, 1), None, True)
    )
    data.role_is_backup[("E001", "B002", "P001")] = True
    data.eligible_brand_processes["E001"].add(("B002", "P001"))

    data.working_rules[("B002", "P001")] = [
        WorkingRuleData("WR002", "B002", "P001", {0: True, 1: True, 2: True, 3: True, 4: True, 5: True, 6: False}, "CLOSED", date(2026, 1, 1), None)
    ]
    data.coverage_requirements[("B001", "P001")][0].required_hours_per_employee = req_hours_b1
    data.coverage_requirements[("B001", "P001")][0].required_minutes_per_employee = int(round(req_hours_b1 * 60))
    data.coverage_requirements[("B002", "P001")] = [
        CoverageRequirementData("COV002", "B002", "P001", min_staff, 1, req_hours_b2, int(round(req_hours_b2 * 60)), date(2026, 1, 1), None)
    ]

    for d in data.dates:
        data.daily_eligibility[("E001", d)].add(("B002", "P001"))
        data.daily_coverage[("B001", "P001", d)] = (1, 1, req_hours_b1)
        data.daily_coverage[("B002", "P001", d)] = (min_staff, 1, req_hours_b2)
        if d.weekday() != 6 and d != date(2026, 12, 31):
            data.operating_processes[d].add(("B002", "P001"))


class TestModelBuilder(unittest.TestCase):
    """Focused test suite for Step 4 CP-SAT Model Builder."""

    def test_01_validation_gate_and_agreed_model_config_defaults(self):
        """Pre-solver validation blocks invalid inputs; ModelConfig matches finalized defaults."""
        cfg = ModelConfig()
        self.assertEqual(cfg.mode, "STRICT")
        self.assertTrue(cfg.allow_multi_brand_per_shift)
        self.assertIsNone(cfg.max_brands_per_employee_per_day)
        self.assertEqual(cfg.weekly_off_quota_mode, "MINIMUM")
        self.assertTrue(cfg.capacity_counts_full_shift_hours)
        self.assertEqual(cfg.trailing_partial_week_policy, "PROPORTIONAL")
        self.assertEqual(cfg.holiday_on_fixed_off_policy, "COMPENSATORY_ROLLOVER")

        # Invalid configs rejected cleanly
        with self.assertRaises(ValueError):
            ModelConfig(mode="INVALID").validate()
        with self.assertRaises(ValueError):
            ModelConfig(max_brands_per_employee_per_day=0).validate()
        with self.assertRaises(ValueError):
            ModelConfig(weekly_off_quota_mode="OTHER").validate()

        # Blocking validation error raises PreSolverValidationError before creating model variables
        bad_data = build_valid_fixture()
        del bad_data.capacities["E001"]
        with self.assertRaises(PreSolverValidationError) as ctx:
            build_roster_model(bad_data)
        self.assertIn("MISSING_EMPLOYEE_CAPACITY", ctx.exception.validation_result.error_codes)

    def test_02_h1_daily_status_partition_and_absences(self):
        """H1 locks LEAVE, COMP_OFF, and UNAVAILABLE days cleanly and partitions all other days to 1."""
        data = _build_single_emp_feasible_fixture()
        # Close absence test dates so employee can take absences without coverage failure
        for d in (date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 12)):
            data.operating_processes[d] = set()

        data.absences[("E001", date(2026, 12, 10))] = AbsenceRecord("E001", date(2026, 12, 10), "LEAVE", "LR1", "leave_requests")
        data.absences[("E001", date(2026, 12, 11))] = AbsenceRecord("E001", date(2026, 12, 11), "COMP_OFF", "CO1", "comp_offs")
        data.absences[("E001", date(2026, 12, 12))] = AbsenceRecord("E001", date(2026, 12, 12), "UNAVAILABLE", "AV1", "employee_availability")

        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        self.assertEqual(built.model.Validate(), "")

        status, solver = _check_feasibility(built)
        self.assertIn(status, (cp_model.OPTIMAL, cp_model.FEASIBLE))

        for abs_date in (date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 12)):
            self.assertEqual(solver.Value(built.x[("E001", abs_date)]), 0)
            self.assertEqual(solver.Value(built.is_off[("E001", abs_date)]), 0)
            self.assertEqual(solver.Value(built.is_holiday[("E001", abs_date)]), 0)
            self.assertEqual(solver.Value(built.is_unscheduled[("E001", abs_date)]), 0)

        for d in data.dates:
            if d not in {date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 12)}:
                total = (
                    solver.Value(built.x[("E001", d)])
                    + solver.Value(built.is_off[("E001", d)])
                    + solver.Value(built.is_holiday[("E001", d)])
                    + solver.Value(built.is_unscheduled[("E001", d)])
                )
                self.assertEqual(total, 1)

    def test_03_h2_work_process_linking_and_bidirectional_brand_caps(self):
        """H2 avoids double headcount; bidirectional brand_active prevents bypassing brand limits."""
        # Multi-brand allowed (max_brands=None) -> 1 employee covers B001 (3h) + B002 (3h) = 6h <= 8h shift
        data = _build_single_emp_feasible_fixture()
        _add_second_brand_to_fixture(data, req_hours_b1=3.0, req_hours_b2=3.0, min_staff=1)
        built_allowed = build_roster_model(data, ModelConfig(mode="STRICT", allow_multi_brand_per_shift=True))
        self.assertEqual(built_allowed.model.Validate(), "")
        self.assertEqual(len(built_allowed.brand_active), 0)  # Unset cap creates no brand_active vars
        status, solver = _check_feasibility(built_allowed)
        self.assertIn(status, (cp_model.OPTIMAL, cp_model.FEASIBLE))

        # Check bidirectional brand_active variables with max_brands_per_employee_per_day = 1
        data_cap1 = _build_single_emp_feasible_fixture()
        _add_second_brand_to_fixture(data_cap1, req_hours_b1=3.0, req_hours_b2=3.0, min_staff=1)
        built_cap1 = build_roster_model(
            data_cap1,
            ModelConfig(mode="STRICT", allow_multi_brand_per_shift=True, max_brands_per_employee_per_day=1),
        )
        self.assertEqual(built_cap1.model.Validate(), "")
        self.assertGreater(len(built_cap1.brand_active), 0)
        # 1 employee cannot cover BOTH B001 (min=1) and B002 (min=1) on the same day when capped to 1 brand/day
        status_cap1, _ = _check_feasibility(built_cap1)
        self.assertEqual(status_cap1, cp_model.INFEASIBLE)

        # Verify reverse direction: if B002 min_staff=0 and brand_active=1 is forced, y must be 1
        data_rev = _build_single_emp_feasible_fixture()
        _add_second_brand_to_fixture(data_rev, req_hours_b1=3.0, req_hours_b2=3.0, min_staff=0)
        built_rev = build_roster_model(
            data_rev,
            ModelConfig(mode="STRICT", max_brands_per_employee_per_day=2),
        )
        test_d = date(2026, 12, 7)
        built_rev.model.Add(built_rev.brand_active[("E001", test_d, "B002")] == 1)
        status_rev, solver_rev = _check_feasibility(built_rev)
        self.assertIn(status_rev, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        self.assertEqual(solver_rev.Value(built_rev.y[("E001", test_d, "B002", "P001")]), 1)

        # Also verify allow_multi_brand_per_shift=False enforces cap=1
        built_single = build_roster_model(data_cap1, ModelConfig(mode="STRICT", allow_multi_brand_per_shift=False))
        status_single, _ = _check_feasibility(built_single)
        self.assertEqual(status_single, cp_model.INFEASIBLE)

    def test_04_h3_h4_h5_allocation_vs_full_shift_capacity(self):
        """H3 packs allocation hours into net shift minutes while H5 charges full net shift minutes."""
        # Case A: 2h+2h = 4h allocation fits in 8h shift, but capacity_counts_full_shift_hours=True
        # checks 8h shift net minutes against max_hours_per_day=6.0h -> INFEASIBLE under Option A!
        data = _build_single_emp_feasible_fixture()
        _add_second_brand_to_fixture(data, req_hours_b1=2.0, req_hours_b2=2.0, min_staff=1)
        data.capacities["E001"].max_hours_per_day = 6.0

        built_full = build_roster_model(data, ModelConfig(mode="STRICT", capacity_counts_full_shift_hours=True))
        self.assertEqual(built_full.model.Validate(), "")
        status_full, _ = _check_feasibility(built_full)
        self.assertEqual(status_full, cp_model.INFEASIBLE)

        # Case B: Same fixture with capacity_counts_full_shift_hours=False checks 4h workload <= 6h -> FEASIBLE
        built_work = build_roster_model(data, ModelConfig(mode="STRICT", capacity_counts_full_shift_hours=False))
        status_work, solver_work = _check_feasibility(built_work)
        self.assertIn(status_work, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        self.assertEqual(solver_work.Value(built_work.x[("E001", date(2026, 12, 7))]), 1)

        # Case C: Workload packing H3: 4.5h + 4.5h = 9.0h > 8.0h General shift -> INFEASIBLE
        data_overpack = _build_single_emp_feasible_fixture()
        _add_second_brand_to_fixture(data_overpack, req_hours_b1=4.5, req_hours_b2=4.5, min_staff=1)
        built_overpack = build_roster_model(data_overpack, ModelConfig(mode="STRICT"))
        status_overpack, _ = _check_feasibility(built_overpack)
        self.assertEqual(status_overpack, cp_model.INFEASIBLE)

    def test_05_h6_partial_weeks_midweek_proration_and_boundary_history(self):
        """H6 computes sum(cap_weekly_min / 7) on partial/split weeks and sums prior+current boundary hours."""
        data = build_valid_fixture()
        # Split capacity in Dec 2026: Dec 1-15 @ 48h/wk (2880m), Dec 16-31 @ 35h/wk (2100m)
        cap1 = CapacityData("CAP1", "E001", 8.0, 48.0, 11.0, date(2026, 12, 1), date(2026, 12, 15))
        cap2 = CapacityData("CAP2", "E001", 8.0, 35.0, 11.0, date(2026, 12, 16), date(2026, 12, 31))
        data.capacities.clear()
        data.capacity_records["E001"] = [cap1, cap2]
        for d in data.dates:
            data.daily_capacity[("E001", d)] = cap1 if d.day <= 15 else cap2

        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        self.assertEqual(built.model.Validate(), "")

        # Verify exact weekly capacity limits via shared H6 rules:
        # W49 (Dec 1-6, 6d partial @ 48h, no prior history): 2880m (48.00h, full weekly cap; H5 bounds each day to 8h)
        self.assertEqual(built.weekly_capacity_limits_minutes[("E001", 2026, 49)], 2880)
        # W50 (Dec 7-13, 7 days @ 48h): 2880m (48.00h)
        self.assertEqual(built.weekly_capacity_limits_minutes[("E001", 2026, 50)], 2880)
        # W51 (Dec 14-20, 2d @ 48h + 5d @ 35h): round((2*2880 + 5*2100)/7) = round(16260/7) = 2323m (38.72h)
        self.assertEqual(built.weekly_capacity_limits_minutes[("E001", 2026, 51)], 2323)
        # W52 (Dec 21-27, 7 days @ 35h): 2100m (35.00h)
        self.assertEqual(built.weekly_capacity_limits_minutes[("E001", 2026, 52)], 2100)
        # W53 (Dec 28-31, 4d partial @ 35h, no prior history): 2100m (35.00h)
        self.assertEqual(built.weekly_capacity_limits_minutes[("E001", 2026, 53)], 2100)

        # Also verify uniform 48h 4-day trailing partial week keeps 2880m (48.00h)
        built_uniform = build_roster_model(build_valid_fixture(), ModelConfig(mode="STRICT"))
        self.assertEqual(built_uniform.weekly_capacity_limits_minutes[("E001", 2026, 53)], 2880)

        # Safeguard 2: Boundary week with published history (Nov 30 had 8h=480m worked -> 48h - 8h = 40h remaining for Dec 1-6)
        data_hist = build_valid_fixture()
        # Keep Dec 1-6 open (6 days) and require 6 shifts in Dec 1-6 -> 6 * 8h = 48h + 8h prior = 56h > 48h!
        # Wait: make shifts 8h only, 6 days open -> 5 shifts + 1 prior = 48h fits, 6 shifts = 56h infeasible
        prior_ctx = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                has_published_history=True,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=2400,  # 40h already worked on prior days -> max 1 shift (8h) left!
                boundary_week_prior_weekly_cap_minutes=2880,
            )
        }
        built_hist = build_roster_model(data_hist, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx)
        self.assertEqual(built_hist.weekly_capacity_limits_minutes[("E001", 2026, 49)], 2880)
        status_hist, _ = _check_feasibility(built_hist)
        self.assertEqual(status_hist, cp_model.INFEASIBLE)  # Cannot work 6 days in Dec 1-6 when 40h already used

    def test_06_h7_unified_cumulative_weekly_off_ledger(self):
        """H7 uses one cumulative ledger in integer sevenths without double counting across weeks/months."""
        # Scenario A: Cold start Dec 2026, uniform FLEXIBLE 1/wk -> 31 accrued sevenths, floor=4, ending=3/7
        data = build_valid_fixture()
        # Allow Sunday/any day unscheduled/off by keeping Sun closed and reducing min_staff on weekdays to 0
        for d in data.dates:
            data.operating_processes[d] = set()

        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        self.assertEqual(built.model.Validate(), "")
        ledger = built.weekly_off_ledgers["E001"]
        self.assertEqual(ledger.prior_carry_forward_sevenths, 0)
        self.assertEqual(ledger.current_period_accrual_sevenths, 31)
        self.assertEqual(ledger.total_accrued_sevenths, 31)
        self.assertEqual(ledger.gross_monthly_target_offs, 4)
        self.assertEqual(ledger.actual_offs_already_taken, 0)
        self.assertEqual(ledger.remaining_required_offs, 4)
        self.assertEqual(ledger.ending_fractional_balance_sevenths, 3)
        self.assertEqual([w.required_offs_in_month for w in ledger.weekly_breakdown], [0, 1, 1, 1, 1])

        status, solver = _check_feasibility(built)
        self.assertIn(status, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        solved_offs = sum(solver.Value(built.is_off[("E001", d)]) for d in data.dates)
        self.assertGreaterEqual(solved_offs, 4)

        # Scenario B: Continuous Nov (30d @ 1/wk) -> Dec (31d @ 1/wk) where Nov took 5 offs including Nov 30 (Mon).
        # Nov month-end net carry-forward = 30 - 35 = -5 sevenths (already includes Nov 30's +1/7 and -7/7 off!).
        # Dec starts with cf = -5 -> total = -5 + 31 = 26 -> floor(26/7) = 3 remaining in Dec, ending = 5/7.
        # W49 (Nov 30 - Dec 6) requires 0 additional offs in Dec 1-6; total across 61 days = 5 + 3 = 8 = floor(61/7).
        prior_ctx = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                carry_forward_sevenths=-5,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=1,
                has_published_history=True,
            )
        }
        built_cf = build_roster_model(data, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx)
        ledger_cf = built_cf.weekly_off_ledgers["E001"]
        self.assertEqual(ledger_cf.prior_carry_forward_sevenths, -5)
        self.assertEqual(ledger_cf.total_accrued_sevenths, 26)
        self.assertEqual(ledger_cf.gross_monthly_target_offs, 3)
        self.assertEqual(ledger_cf.actual_offs_already_taken, 1)
        self.assertEqual(ledger_cf.remaining_required_offs, 3)
        self.assertEqual(ledger_cf.ending_fractional_balance_sevenths, 5)
        self.assertEqual(ledger_cf.weekly_breakdown[0].prior_boundary_offs_credited, 1)
        self.assertEqual([w.required_offs_in_month for w in ledger_cf.weekly_breakdown], [0, 1, 1, 1, 0])

        # Scenario C: Positive non-zero carry-forward (+2/7) WITH non-zero prior boundary accrual (+1/7)
        # AND non-zero prior boundary off (Nov took 4 offs across 30 days, with 1 of them on Nov 30):
        # cf = 30 - 28 = +2 already counts Nov 30's accrual & off once -> total = 2 + 31 = 33/7 -> 4 offs, ending = 5/7!
        prior_ctx_pos_with_off = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                carry_forward_sevenths=2,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=1,
                has_published_history=True,
            )
        }
        built_pos_off = build_roster_model(data, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx_pos_with_off)
        ledger_pos_off = built_pos_off.weekly_off_ledgers["E001"]
        self.assertEqual(ledger_pos_off.total_accrued_sevenths, 33)
        self.assertEqual(ledger_pos_off.gross_monthly_target_offs, 4)
        self.assertEqual(ledger_pos_off.actual_offs_already_taken, 1)
        self.assertEqual(ledger_pos_off.remaining_required_offs, 4)
        self.assertEqual(ledger_pos_off.ending_fractional_balance_sevenths, 5)
        self.assertEqual([w.required_offs_in_month for w in ledger_pos_off.weekly_breakdown], [1, 1, 1, 1, 0])

        # Scenario D: Positive non-zero carry-forward (+2/7) WITH non-zero prior boundary accrual (+1/7)
        # and 0 boundary offs (Nov took 4 offs in Nov 1-29 and worked Nov 30):
        # cf = +2 already includes Nov 30's +1/7 -> total = 2 + 31 = 33/7 -> 4 offs ([1, 1, 1, 1, 0]), ending = 5/7!
        prior_ctx_pos_work = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                carry_forward_sevenths=2,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=0,
                has_published_history=True,
            )
        }
        built_pos_work = build_roster_model(data, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx_pos_work)
        ledger_pos_work = built_pos_work.weekly_off_ledgers["E001"]
        self.assertEqual(ledger_pos_work.total_accrued_sevenths, 33)
        self.assertEqual(ledger_pos_work.gross_monthly_target_offs, 4)
        self.assertEqual(ledger_pos_work.actual_offs_already_taken, 0)
        self.assertEqual(ledger_pos_work.remaining_required_offs, 4)
        self.assertEqual(ledger_pos_work.ending_fractional_balance_sevenths, 5)
        self.assertEqual([w.required_offs_in_month for w in ledger_pos_work.weekly_breakdown], [1, 1, 1, 1, 0])

        # Scenario E: Mid-week effective-dated policy split (Dec 1-15: 1/wk FLEXIBLE, Dec 16-31: 2/wk FLEXIBLE)
        # Dec 1-15 = 15 * 1 = 15/7; Dec 16-31 = 16 * 2 = 32/7 -> total = 47/7 -> monthly floor = 6, ending = 5/7
        data_split = build_valid_fixture()
        for d in data_split.dates:
            data_split.operating_processes[d] = set()
        pol1 = WeeklyOffPolicyData("WOP1", "E001", 1, "FLEXIBLE", [], date(2026, 12, 1), date(2026, 12, 15), True)
        pol2 = WeeklyOffPolicyData("WOP2", "E001", 2, "FLEXIBLE", [], date(2026, 12, 16), date(2026, 12, 31), True)
        data_split.weekly_off_policies.clear()
        data_split.weekly_off_policy_records["E001"] = [pol1, pol2]
        for d in data_split.dates:
            data_split.daily_weekly_off_policy[("E001", d)] = pol1 if d.day <= 15 else pol2

        built_split = build_roster_model(data_split, ModelConfig(mode="STRICT"))
        ledger_split = built_split.weekly_off_ledgers["E001"]
        self.assertEqual(ledger_split.current_period_accrual_sevenths, 47)
        self.assertEqual(ledger_split.gross_monthly_target_offs, 6)
        self.assertEqual(ledger_split.remaining_required_offs, 6)
        self.assertEqual(ledger_split.ending_fractional_balance_sevenths, 5)
        # W51 (Dec 14-20): 2 days * 1 + 5 days * 2 = 12 sevenths accrued
        self.assertEqual(ledger_split.weekly_breakdown[2].accrued_sevenths, 12)

    def test_07_h8_fixed_offs_leave_absorption_and_manager_pending_rollover(self):
        """H8 locks fixed offs without moving them, absorbs leave, and keeps holiday rollover manager-pending."""
        data = _build_single_emp_feasible_fixture()
        # FIXED Friday (4) -> Fridays in Dec 2026: 4, 11, 18, 25
        # Make Fridays non-operating for B001/P001 so fixed offs don't fail coverage
        data.working_rules[("B001", "P001")][0].weekdays[4] = False
        for d in data.dates:
            if d.weekday() == 4:
                data.operating_processes[d] = set()
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            "WOP1", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True
        )
        # Approved leave on Fri Dec 11 (absorbed, NO extra off granted)
        data.absences[("E001", date(2026, 12, 11))] = AbsenceRecord("E001", date(2026, 12, 11), "LEAVE", "LR1", "leave_requests")
        # Public Holiday on Fri Dec 25 (HOLIDAY + pending ProposedReplacementOffRequirement)
        data.public_holidays[date(2026, 12, 25)] = PublicHolidayData("H001", "Christmas", date(2026, 12, 25), "IN-MH")

        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        self.assertEqual(built.model.Validate(), "")

        # Verify pending replacement-off requirement created WITHOUT auto-approving comp_off or auto-scheduling is_off
        self.assertEqual(len(built.replacement_off_requirements), 1)
        req = built.replacement_off_requirements[0]
        self.assertEqual(req.employee_id, "E001")
        self.assertEqual(req.holiday_date, date(2026, 12, 25))
        self.assertEqual(req.status, "PENDING_MANAGER_SELECTION")
        self.assertFalse(req.auto_approved_comp_off)
        self.assertFalse(req.requires_carry_forward_review)
        # Candidate dates must be >= Dec 25 and exclude Dec 25 (holiday/fixed-off) -> Dec 26..31
        self.assertEqual(
            req.eligible_candidate_dates,
            [date(2026, 12, day) for day in range(26, 32)],
        )

        # Verify solver keeps fixed offs strictly on Dec 4 & Dec 18, LEAVE on Dec 11, HOLIDAY on Dec 25,
        # and ZERO is_off assigned on any non-Friday (no automatic replacement off scheduled!)
        status, solver = _check_feasibility(built)
        self.assertIn(status, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        self.assertEqual(solver.Value(built.is_off[("E001", date(2026, 12, 4))]), 1)
        self.assertEqual(solver.Value(built.is_off[("E001", date(2026, 12, 11))]), 0)
        self.assertEqual(solver.Value(built.is_off[("E001", date(2026, 12, 18))]), 1)
        self.assertEqual(solver.Value(built.is_holiday[("E001", date(2026, 12, 25))]), 1)
        self.assertEqual(solver.Value(built.is_off[("E001", date(2026, 12, 25))]), 0)

        for d in data.dates:
            if d.weekday() != 4:
                self.assertEqual(solver.Value(built.is_off[("E001", d)]), 0)

        # Verify ledger separation: Dec 11 leave absorbed (1), Dec 25 holiday NOT absorbed (pending=1, 7/7)
        ledger = built.weekly_off_ledgers["E001"]
        self.assertEqual(ledger.total_accrued_sevenths, 31)
        self.assertEqual(ledger.remaining_required_offs, 2)  # Dec 4 and Dec 18
        self.assertEqual(ledger.fixed_absorbed_adjustment, 1)  # Dec 11 leave ONLY
        self.assertEqual(ledger.pending_replacement_offs_count, 1)  # Dec 25 holiday ONLY
        self.assertEqual(ledger.pending_replacement_sevenths, 7)
        self.assertEqual(ledger.ending_fractional_balance_sevenths, 10)  # 31 - 7*(2+1) retains pending 7/7 + 3/7
        self.assertEqual(ledger.post_replacement_fractional_balance_sevenths, 3)

        # Edge case: Public Holiday on Dec 31 (Thu) with FIXED Thu -> zero candidates in same month -> carry-forward review flagged!
        data_dec31 = _build_single_emp_feasible_fixture()
        data_dec31.working_rules[("B001", "P001")][0].weekdays[3] = False
        for d in data_dec31.dates:
            if d.weekday() == 3:
                data_dec31.operating_processes[d] = set()
        data_dec31.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            "WOP1", "E001", 1, "FIXED", [3], date(2026, 1, 1), None, True
        )
        data_dec31.public_holidays[date(2026, 12, 31)] = PublicHolidayData("H002", "YearEnd", date(2026, 12, 31), "IN-MH")
        built_dec31 = build_roster_model(data_dec31, ModelConfig(mode="STRICT"))
        self.assertEqual(len(built_dec31.replacement_off_requirements), 1)
        self.assertEqual(built_dec31.replacement_off_requirements[0].eligible_candidate_dates, [])
        self.assertTrue(built_dec31.replacement_off_requirements[0].requires_carry_forward_review)

    def test_08_h9_shift_rest_and_day0_published_vs_cold_start(self):
        """H9 blocks Evening->Morning (<11h rest) inside month and from published Day 0 only."""
        data = _build_single_emp_feasible_fixture()
        g_m, n_m, n_h = calculate_shift_durations(time(8, 0), time(16, 0), 60)
        sh_morn = ShiftData("SH002", "MORN", "Morning", time(8, 0), time(16, 0), 60, g_m, n_m, n_h, True)
        g_e, n_e, n_eh = calculate_shift_durations(time(14, 0), time(22, 0), 60)
        sh_even = ShiftData("SH003", "EVEN", "Evening", time(14, 0), time(22, 0), 60, g_e, n_e, n_eh, True)
        data.shifts = {"SH002": sh_morn, "SH003": sh_even}
        data.rest_matrix = {
            (s1.shift_id, s2.shift_id): calculate_rest_hours_between_shifts(s1, s2)
            for s1 in data.shifts.values()
            for s2 in data.shifts.values()
        }

        # Within-month check: Evening on Dec 7 forces Morning on Dec 8 to be impossible
        built_cold = build_roster_model(data, ModelConfig(mode="STRICT"))
        built_cold.model.Add(built_cold.s_assign[("E001", date(2026, 12, 7), "SH003")] == 1)
        built_cold.model.Add(built_cold.s_assign[("E001", date(2026, 12, 8), "SH002")] == 1)
        st_infeas, _ = _check_feasibility(built_cold)
        self.assertEqual(st_infeas, cp_model.INFEASIBLE)

        # Cold start (empty day_0_shifts): Day 1 Morning MUST remain allowed (zero fabrication)
        built_day1_ok = build_roster_model(data, ModelConfig(mode="STRICT"))
        built_day1_ok.model.Add(built_day1_ok.s_assign[("E001", date(2026, 12, 1), "SH002")] == 1)
        st_ok, _ = _check_feasibility(built_day1_ok)
        self.assertIn(st_ok, (cp_model.OPTIMAL, cp_model.FEASIBLE))

        # Published Day 0 Evening shift (22:00) -> Day 1 Morning (08:00) = 10h < 11h MUST be blocked!
        data.day_0_shifts["E001"] = HistoricalShiftData("E001", date(2026, 11, 30), "SH003", time(22, 0), "WORK")
        built_day0_blocked = build_roster_model(data, ModelConfig(mode="STRICT"))
        built_day0_blocked.model.Add(built_day0_blocked.s_assign[("E001", date(2026, 12, 1), "SH002")] == 1)
        st_blocked, _ = _check_feasibility(built_day0_blocked)
        self.assertEqual(st_blocked, cp_model.INFEASIBLE)

    def test_09_h10_h11_h12_holiday_bounds_closures_and_strict_vs_diagnostic(self):
        """H10/H11 block ordinary-day holidays & closed processes; H12 allows Diagnostic shortage slack only."""
        data = build_valid_fixture()
        data.public_holidays[date(2026, 12, 25)] = PublicHolidayData("H001", "Christmas", date(2026, 12, 25), "IN-MH")
        data.operating_processes[date(2026, 12, 25)] = set()  # CLOSED on Dec 25

        # Require min_staff=2 on B001/P001 while only 1 employee exists -> STRICT infeasible, DIAGNOSTIC feasible!
        data.coverage_requirements[("B001", "P001")][0].minimum_staff = 2
        data.coverage_requirements[("B001", "P001")][0].maximum_staff = 2
        for d in data.dates:
            data.daily_coverage[("B001", "P001", d)] = (2, 2, 3.0)

        built_strict = build_roster_model(data, ModelConfig(mode="STRICT"))
        self.assertEqual(built_strict.model.Validate(), "")
        self.assertEqual(len(built_strict.shortage_hc), 0)
        st_strict, _ = _check_feasibility(built_strict)
        self.assertEqual(st_strict, cp_model.INFEASIBLE)

        built_diag = build_roster_model(data, ModelConfig(mode="DIAGNOSTIC"))
        self.assertEqual(built_diag.model.Validate(), "")
        self.assertGreater(len(built_diag.shortage_hc), 0)
        st_diag, solver_diag = _check_feasibility(built_diag)
        self.assertIn(st_diag, (cp_model.OPTIMAL, cp_model.FEASIBLE))

        # Verify H10: zero HOLIDAY on ordinary working day Dec 10; H11: zero work on closed Dec 25
        self.assertEqual(solver_diag.Value(built_diag.is_holiday[("E001", date(2026, 12, 10))]), 0)
        self.assertEqual(solver_diag.Value(built_diag.y[("E001", date(2026, 12, 25), "B001", "P001")]), 0)
        # Verify shortage recorded for operating day Dec 10 (max_staff=2, only 1 employee -> shortage >= 1)
        self.assertGreaterEqual(solver_diag.Value(built_diag.shortage_hc[("B001", "P001", date(2026, 12, 10))]), 1)

    def test_10_live_december_2026_db_model_validation(self):
        """Construct STRICT and DIAGNOSTIC CpModels from live PostgreSQL December 2026 data and call Validate()."""
        engine = create_engine(settings.get_database_url())
        try:
            with Session(engine) as session:
                data = load_scheduling_data(session, year=2026, month=12, region_code="IN-MH")
        finally:
            engine.dispose()

        expected_y_vars = sum(
            1
            for asgn in data.assignments
            if asgn.employee_id in data.employees
            for d in data.dates
            if asgn.valid_from <= d and (asgn.valid_to is None or asgn.valid_to >= d)
        )
        expected_daily_eligibility_pairs = sum(
            len(data.daily_eligibility.get((emp_id, d), set()))
            for emp_id in data.employees
            for d in data.dates
        )
        self.assertGreater(len(data.assignments), 0)
        self.assertEqual(expected_y_vars, expected_daily_eligibility_pairs)

        built_strict = build_roster_model(data, ModelConfig(mode="STRICT"))
        self.assertEqual(built_strict.model.Validate(), "")
        self.assertEqual(len(built_strict.x), len(data.employees) * len(data.dates))
        self.assertEqual(len(built_strict.y), expected_y_vars)
        self.assertEqual(len(built_strict.s_assign), len(data.employees) * len(data.dates) * len(data.shifts))
        self.assertEqual(len(built_strict.shortage_hc), 0)
        self.assertEqual(len(built_strict.weekly_off_ledgers), len(data.employees))
        self.assertEqual(built_strict.weekly_off_ledgers["E001"].remaining_required_offs, 4)
        self.assertEqual(built_strict.weekly_off_ledgers["E001"].ending_fractional_balance_sevenths, 3)

        built_diag = build_roster_model(data, ModelConfig(mode="DIAGNOSTIC"))
        self.assertEqual(built_diag.model.Validate(), "")
        self.assertGreater(len(built_diag.shortage_hc), 0)
        self.assertEqual(len(built_diag.stage0_shortage_terms), len(built_diag.shortage_hc))
        self.assertEqual(len(built_diag.stage1_shift_terms), len(data.employees) * len(data.dates))
        self.assertGreater(len(built_diag.stage2_backup_terms), 0)
        self.assertEqual(len(built_diag.stage3_allocation_terms), expected_y_vars)

    def test_11_h6_published_history_without_historical_capacity_no_fallback(self):
        """When published history exists without verified prior capacity, never assume current-month capacity."""
        # Current month capacity is 35.0h/wk (2100m), differing from a 48.0h/wk previous month.
        # Use 7.0h shift (420m) and 4 open days in W49 (Dec 1-4 = 1680m) and <=3 open days in W50-W53.
        data = _build_single_emp_feasible_fixture()
        g_m, n_m, n_h = calculate_shift_durations(time(8, 0), time(16, 0), 60)
        data.shifts = {
            "SH002": ShiftData("SH002", "MORN", "Morning", time(8, 0), time(16, 0), 60, g_m, n_m, n_h, True)
        }
        data.rest_matrix = {("SH002", "SH002"): calculate_rest_hours_between_shifts(data.shifts["SH002"], data.shifts["SH002"])}
        data.capacities["E001"].max_hours_per_week = 35.0

        # Open Mon, Tue, Thu, Fri in W49 (4 days = 1680m <= 1800m Dec 1-6 quota), Mon-Wed later weeks (<= 21h)
        open_dates = {
            date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 5),
            date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9),
            date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16),
            date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23),
            date(2026, 12, 28), date(2026, 12, 29),
        }
        for d in data.dates:
            data.operating_processes[d] = {("B001", "P001")} if d in open_dates else set()

        # Case A: Published history has Nov 30 work=480m, but prior weekly capacity is None (unverified).
        # Instead of assuming prior 35h/wk (480 + 1680 = 2160 > 2100), evaluates over current-month
        # dates (1680 <= 2100) and reports HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED cleanly.
        ctx_unverified = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                has_published_history=True,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=480,
                boundary_week_prior_weekly_cap_minutes=None,
            )
        }
        built_unverified = build_roster_model(data, ModelConfig(mode="STRICT"), prior_month_context=ctx_unverified)
        self.assertEqual(built_unverified.model.Validate(), "")
        self.assertEqual(built_unverified.weekly_capacity_limits_minutes[("E001", 2026, 49)], 2100)

        warn_codes = [w.code for w in built_unverified.historical_capacity_warnings]
        self.assertIn("HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED", warn_codes)

        status_unv, _ = _check_feasibility(built_unverified)
        self.assertIn(status_unv, (cp_model.OPTIMAL, cp_model.FEASIBLE))

        # Case B: Verified prior capacity 48.0h (2880m) differs from Dec 35.0h (2100m):
        # full_week_cap = round((1 * 2880 + 6 * 2100) / 7) = 2211m >= 480 + 1680 (2160m) -> FEASIBLE, 0 warnings.
        ctx_verified_48 = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                has_published_history=True,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=480,
                boundary_week_prior_weekly_cap_minutes=2880,
            )
        }
        built_verified_48 = build_roster_model(data, ModelConfig(mode="STRICT"), prior_month_context=ctx_verified_48)
        self.assertEqual(built_verified_48.model.Validate(), "")
        self.assertEqual(built_verified_48.weekly_capacity_limits_minutes[("E001", 2026, 49)], 2211)
        self.assertEqual(len(built_verified_48.historical_capacity_warnings), 0)
        status_ver48, _ = _check_feasibility(built_verified_48)
        self.assertIn(status_ver48, (cp_model.OPTIMAL, cp_model.FEASIBLE))

        # Case C: Verified prior capacity 35.0h (2100m): 480 + 1680 = 2160m > 2100m -> INFEASIBLE.
        ctx_verified_35 = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                has_published_history=True,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=480,
                boundary_week_prior_weekly_cap_minutes=2100,
            )
        }
        built_verified_35 = build_roster_model(data, ModelConfig(mode="STRICT"), prior_month_context=ctx_verified_35)
        status_ver35, _ = _check_feasibility(built_verified_35)
        self.assertEqual(status_ver35, cp_model.INFEASIBLE)

    def test_12_validation_gate_rejects_stale_or_mismatched_validation_result(self):
        """Passing a valid PreSolverValidationResult from another/unmodified fixture must not bypass validation."""
        from app.solver.pre_solver_validator import validate_scheduling_data

        valid_data = build_valid_fixture()
        valid_result = validate_scheduling_data(valid_data)
        self.assertTrue(valid_result.is_valid)

        # Different invalid fixture passed alongside valid_result from valid_data
        other_invalid_data = build_valid_fixture()
        del other_invalid_data.weekly_off_policies["E001"]
        other_invalid_data.unresolved_policy_employees.add("E001")

        with self.assertRaises(PreSolverValidationError) as ctx_other:
            build_roster_model(other_invalid_data, validation_result=valid_result)
        self.assertIn("MISSING_WEEKLY_OFF_POLICY", ctx_other.exception.validation_result.error_codes)

        # Mutated valid_data after valid_result was obtained must also be rejected
        del valid_data.capacities["E001"]
        with self.assertRaises(PreSolverValidationError) as ctx_mutated:
            build_roster_model(valid_data, validation_result=valid_result)
        self.assertIn("MISSING_EMPLOYEE_CAPACITY", ctx_mutated.exception.validation_result.error_codes)

    def test_13_fixed_off_leave_vs_holiday_ledger_accounting(self):
        """Verify leave absorption vs. pending holiday replacement ledger math separately."""
        # Case A: Leave ONLY on fixed Friday (Dec 11) -> 0 replacement reqs, absorbed=1, pending=0, ending=3/7
        data_leave = _build_single_emp_feasible_fixture()
        data_leave.working_rules[("B001", "P001")][0].weekdays[4] = False
        for d in data_leave.dates:
            if d.weekday() == 4:
                data_leave.operating_processes[d] = set()
        data_leave.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            "WOP1", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True
        )
        data_leave.absences[("E001", date(2026, 12, 11))] = AbsenceRecord(
            "E001", date(2026, 12, 11), "LEAVE", "LR1", "leave_requests"
        )
        built_leave = build_roster_model(data_leave, ModelConfig(mode="STRICT"))
        self.assertEqual(built_leave.model.Validate(), "")
        self.assertEqual(len(built_leave.replacement_off_requirements), 0)
        l_leave = built_leave.weekly_off_ledgers["E001"]
        self.assertEqual(l_leave.remaining_required_offs, 3)  # Dec 4, 18, 25
        self.assertEqual(l_leave.fixed_absorbed_adjustment, 1)  # Dec 11 leave
        self.assertEqual(l_leave.pending_replacement_offs_count, 0)
        self.assertEqual(l_leave.pending_replacement_sevenths, 0)
        self.assertEqual(l_leave.ending_fractional_balance_sevenths, 3)  # 31 - 7*(3+1)
        self.assertEqual(l_leave.post_replacement_fractional_balance_sevenths, 3)

        # Case B: Holiday ONLY on fixed Friday (Dec 25) -> 1 pending req, absorbed=0, pending=1 (7/7), ending=10/7
        data_hol = _build_single_emp_feasible_fixture()
        data_hol.working_rules[("B001", "P001")][0].weekdays[4] = False
        for d in data_hol.dates:
            if d.weekday() == 4:
                data_hol.operating_processes[d] = set()
        data_hol.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            "WOP1", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True
        )
        data_hol.public_holidays[date(2026, 12, 25)] = PublicHolidayData(
            "H001", "Christmas", date(2026, 12, 25), "IN-MH"
        )
        built_hol = build_roster_model(data_hol, ModelConfig(mode="STRICT"))
        self.assertEqual(built_hol.model.Validate(), "")
        self.assertEqual(len(built_hol.replacement_off_requirements), 1)
        req = built_hol.replacement_off_requirements[0]
        self.assertEqual(req.status, "PENDING_MANAGER_SELECTION")
        self.assertFalse(req.auto_approved_comp_off)

        l_hol = built_hol.weekly_off_ledgers["E001"]
        self.assertEqual(l_hol.remaining_required_offs, 3)  # Dec 4, 11, 18
        self.assertEqual(l_hol.fixed_absorbed_adjustment, 0)  # Holiday is NOT absorbed!
        self.assertEqual(l_hol.pending_replacement_offs_count, 1)
        self.assertEqual(l_hol.pending_replacement_sevenths, 7)
        self.assertEqual(l_hol.ending_fractional_balance_sevenths, 10)  # 31 - 7*(3+0)
        self.assertEqual(l_hol.post_replacement_fractional_balance_sevenths, 3)

        status_hol, solver_hol = _check_feasibility(built_hol)
        self.assertIn(status_hol, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        solved_offs = sum(solver_hol.Value(built_hol.is_off[("E001", d)]) for d in data_hol.dates)
        self.assertEqual(solved_offs, 3)  # Exactly Dec 4, 11, 18; zero auto-scheduled replacement off!
        self.assertEqual(solver_hol.Value(built_hol.is_holiday[("E001", date(2026, 12, 25))]), 1)

    def test_14_cross_month_pending_holiday_replacement_handoff(self):
        """Carry pending holiday replacement-off obligation across month boundary separately from fractional CF."""
        from app.solver.model_builder import PendingReplacementOffObligation

        # Month 1 (Dec 2026): FIXED Friday + Dec 25 Christmas -> post_replacement CF=3, pending=1 (7/7), ending=10
        data_dec = _build_single_emp_feasible_fixture()
        data_dec.working_rules[("B001", "P001")][0].weekdays[4] = False
        for d in data_dec.dates:
            if d.weekday() == 4:
                data_dec.operating_processes[d] = set()
        data_dec.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            "WOP1", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True
        )
        data_dec.public_holidays[date(2026, 12, 25)] = PublicHolidayData(
            "H001", "Christmas", date(2026, 12, 25), "IN-MH"
        )
        built_dec = build_roster_model(data_dec, ModelConfig(mode="STRICT"))
        l_dec = built_dec.weekly_off_ledgers["E001"]
        self.assertEqual(l_dec.remaining_required_offs, 3)
        self.assertEqual(l_dec.post_replacement_fractional_balance_sevenths, 3)
        self.assertEqual(l_dec.pending_replacement_offs_count, 1)
        self.assertEqual(l_dec.ending_fractional_balance_sevenths, 10)
        self.assertEqual(len(built_dec.replacement_off_requirements), 1)
        dec_req = built_dec.replacement_off_requirements[0]

        # Hand off Dec -> Jan 2027: normal fractional CF stays 3; pending Dec 25 holiday travels explicitly
        data_jan = build_valid_fixture(2027, 1)
        prior_ctx_jan = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                carry_forward_sevenths=l_dec.post_replacement_fractional_balance_sevenths,
                boundary_week_prior_days=4,  # Dec 28-31
                boundary_week_prior_accrual_sevenths=4,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=4 * 8 * 60,
                boundary_week_prior_weekly_cap_minutes=48 * 60,
                has_published_history=True,
                carried_pending_replacement_offs=[
                    PendingReplacementOffObligation(
                        employee_id=dec_req.employee_id,
                        holiday_date=dec_req.holiday_date,
                        holiday_id=dec_req.holiday_id,
                        holiday_name=dec_req.holiday_name,
                        status=dec_req.status,
                        auto_approved_comp_off=dec_req.auto_approved_comp_off,
                    )
                ],
            )
        }

        built_jan = build_roster_model(data_jan, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx_jan)
        self.assertEqual(built_jan.model.Validate(), "")

        l_jan = built_jan.weekly_off_ledgers["E001"]
        # Normal ledger uses ONLY carry_forward_sevenths=3 (3 + 31 = 34 -> 4 normal offs, normal CF=6)
        self.assertEqual(l_jan.prior_carry_forward_sevenths, 3)
        self.assertEqual(l_jan.current_period_accrual_sevenths, 31)
        self.assertEqual(l_jan.total_accrued_sevenths, 34)
        self.assertEqual(l_jan.gross_monthly_target_offs, 4)
        self.assertEqual(l_jan.remaining_required_offs, 4)
        self.assertEqual(l_jan.post_replacement_fractional_balance_sevenths, 6)

        # Pending replacement obligation stays tracked cleanly outside normal off quota
        self.assertEqual(l_jan.carried_pending_replacement_offs_count, 1)
        self.assertEqual(l_jan.current_period_pending_replacement_offs_count, 0)
        self.assertEqual(l_jan.pending_replacement_offs_count, 1)
        self.assertEqual(l_jan.pending_replacement_sevenths, 7)
        self.assertEqual(l_jan.ending_fractional_balance_sevenths, 13)  # 6 + 7

        self.assertEqual(len(built_jan.replacement_off_requirements), 1)
        jan_req = built_jan.replacement_off_requirements[0]
        self.assertEqual(jan_req.employee_id, "E001")
        self.assertEqual(jan_req.holiday_date, date(2026, 12, 25))
        self.assertEqual(jan_req.holiday_id, "H001")
        self.assertEqual(jan_req.holiday_name, "Christmas")
        self.assertEqual(jan_req.status, "PENDING_MANAGER_SELECTION")
        self.assertFalse(jan_req.auto_approved_comp_off)
        self.assertTrue(jan_req.is_carried_over)
        self.assertTrue(all(d.year == 2027 and d.month == 1 for d in jan_req.eligible_candidate_dates))
        self.assertGreater(len(jan_req.eligible_candidate_dates), 0)

        # CP-SAT does NOT auto-schedule replacement offs or create comp-offs on Mon-Sat open days
        status_jan, solver_jan = _check_feasibility(built_jan)
        self.assertIn(status_jan, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        self.assertEqual(len(data_jan.absences), 0)
        mon_sat_offs = sum(
            solver_jan.Value(built_jan.is_off[("E001", d)])
            for d in data_jan.dates
            if d.weekday() != 6
        )
        self.assertEqual(mon_sat_offs, 0)

    def test_15_h6_partial_weeks_1_to_7_days_shifts_and_validator_parity(self):
        """H6 permits valid 7h/8h shifts across 1-6 day partial weeks, enforces weekly max, and matches validator."""
        from app.solver.independent_validator import validate_roster_solution
        from app.solver.lexicographic_solver import SolverExecutionConfig, solve_roster_model

        def _make_shift(code: str, start_t: time, end_t: time) -> ShiftData:
            g_m, n_m, n_h = calculate_shift_durations(start_t, end_t, 60)
            return ShiftData(code, code, code, start_t, end_t, 60, g_m, n_m, n_h, True)

        # 1. Test 1-day partial week individually with MORNING (420m), EVENING (420m), and GENERAL (480m)
        for sh_code, st_t, en_t, exp_mins in [
            ("MORNING", time(8, 0), time(16, 0), 420),
            ("EVENING", time(14, 0), time(22, 0), 420),
            ("GENERAL", time(9, 0), time(18, 0), 480),
        ]:
            d1 = build_valid_fixture(2026, 11)
            d1.dates = [date(2026, 11, 30)]  # Monday: 1-day partial week
            d1.start_date = d1.dates[0]
            d1.end_date = d1.dates[0]
            sh = _make_shift(sh_code, st_t, en_t)
            d1.shifts = {sh_code: sh}
            d1.rest_matrix = {(sh_code, sh_code): calculate_rest_hours_between_shifts(sh, sh)}
            d1.operating_processes = {date(2026, 11, 30): {("B001", "P001")}}
            d1.daily_coverage[("B001", "P001", date(2026, 11, 30))] = (1, 1, 3.0)

            cfg = ModelConfig(mode="STRICT")
            self.assertTrue(cfg.capacity_counts_full_shift_hours)
            self.assertEqual(cfg.trailing_partial_week_policy, "PROPORTIONAL")

            built_1 = build_roster_model(d1, cfg)
            self.assertEqual(built_1.weekly_capacity_limits_minutes[("E001", 2026, 49)], 2880)
            solve_1 = solve_roster_model(built_1, SolverExecutionConfig(max_time_in_seconds=5.0))
            self.assertIn(solve_1.status, ("OPTIMAL", "FEASIBLE"))
            self.assertEqual(solve_1.day_schedules[0].shift_net_minutes, exp_mins)

            val_1 = validate_roster_solution(d1, solve_1, cfg)
            self.assertTrue(val_1.is_valid, f"Validator failed on 1-day {sh_code}: {val_1.blocking_errors}")
            self.assertEqual(val_1.verified_weekly_capacity_limits_minutes, built_1.weekly_capacity_limits_minutes)
            self.assertEqual(solve_1.weekly_off_ledgers["E001"].current_period_accrual_sevenths, 1)
            self.assertEqual(solve_1.weekly_off_ledgers["E001"].remaining_required_offs, 0)

        # 2. Test partial weeks of lengths 2, 3, 4, 5, 6 and complete 7-day week (all open days = all k days!)
        base_weeks = [
            (2, [date(2026, 12, 28), date(2026, 12, 29)], 0),
            (3, [date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)], 0),
            (4, [date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31)], 0),
            (5, [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)], 0),
            (6, [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 5), date(2026, 12, 6)], 0),
            (7, [date(2026, 12, d) for d in range(7, 14)], 1),  # 7-day week still enforces H7 1 off!
        ]
        for k_len, wk_dates, expected_req_offs in base_weeks:
            dk = build_valid_fixture(2026, 12)
            dk.dates = wk_dates
            dk.start_date = wk_dates[0]
            dk.end_date = wk_dates[-1]
            dk.working_rules[("B001", "P001")][0].weekdays[6] = (k_len < 7)
            # Open ALL k days for k<=6, or 6 days for k=7 (since H7 requires 1 off in 7-day week)
            dk.operating_processes = {}
            for d in wk_dates:
                if k_len == 7 and d.weekday() == 6:
                    dk.operating_processes[d] = set()
                else:
                    dk.operating_processes[d] = {("B001", "P001")}
                    dk.daily_coverage[("B001", "P001", d)] = (1, 1, 3.0)

            built_k = build_roster_model(dk, ModelConfig(mode="STRICT"))
            solve_k = solve_roster_model(built_k, SolverExecutionConfig(max_time_in_seconds=5.0))
            self.assertIn(solve_k.status, ("OPTIMAL", "FEASIBLE"), f"k={k_len} week should solve cleanly")
            val_k = validate_roster_solution(dk, solve_k, ModelConfig(mode="STRICT"))
            self.assertTrue(val_k.is_valid, f"Validator failed on k={k_len}: {val_k.blocking_errors}")
            self.assertEqual(val_k.verified_weekly_capacity_limits_minutes, built_k.weekly_capacity_limits_minutes)
            self.assertEqual(solve_k.weekly_off_ledgers["E001"].remaining_required_offs, expected_req_offs)

        # 3. Ensure actual weekly capacity cap STILL blocks over-capacity schedules on partial weeks:
        # 6-day partial week (Dec 1-6) with max_hours_per_week=35.0h (2100m) and MORNING (420m) shifts:
        # 6 * 420m = 2520m > 2100m -> must prove STRICT INFEASIBLE!
        d_over = build_valid_fixture(2026, 12)
        d_over.dates = [date(2026, 12, d) for d in range(1, 7)]
        d_over.start_date = d_over.dates[0]
        d_over.end_date = d_over.dates[-1]
        d_over.working_rules[("B001", "P001")][0].weekdays[6] = True
        sh_m = _make_shift("MORNING", time(8, 0), time(16, 0))
        d_over.shifts = {"MORNING": sh_m}
        d_over.rest_matrix = {("MORNING", "MORNING"): calculate_rest_hours_between_shifts(sh_m, sh_m)}
        d_over.capacities["E001"].max_hours_per_week = 35.0
        d_over.capacity_records["E001"] = [d_over.capacities["E001"]]
        for d in d_over.dates:
            d_over.daily_capacity[("E001", d)] = d_over.capacities["E001"]
            d_over.operating_processes[d] = {("B001", "P001")}
            d_over.daily_coverage[("B001", "P001", d)] = (1, 1, 3.0)

        built_over = build_roster_model(d_over, ModelConfig(mode="STRICT"))
        self.assertEqual(built_over.weekly_capacity_limits_minutes[("E001", 2026, 49)], 2100)
        st_over, _ = _check_feasibility(built_over)
        self.assertEqual(st_over, cp_model.INFEASIBLE)

        # 4. Complete 7-day week (Dec 7-13) with 7 shifts (420m * 7 = 2940m > 2880m) must remain INFEASIBLE
        d7_over = build_valid_fixture(2026, 12)
        d7_over.dates = [date(2026, 12, d) for d in range(7, 14)]
        d7_over.start_date = d7_over.dates[0]
        d7_over.end_date = d7_over.dates[-1]
        d7_over.shifts = {"MORNING": sh_m}
        d7_over.rest_matrix = {("MORNING", "MORNING"): calculate_rest_hours_between_shifts(sh_m, sh_m)}
        for d in d7_over.dates:
            d7_over.operating_processes[d] = {("B001", "P001")}
            d7_over.daily_coverage[("B001", "P001", d)] = (1, 1, 3.0)
        st7_over, _ = _check_feasibility(build_roster_model(d7_over, ModelConfig(mode="STRICT")))
        self.assertEqual(st7_over, cp_model.INFEASIBLE)

        # 5. Verified prior-month published boundary history on partial week preserves cross-month 48h cap
        d_hist = build_valid_fixture(2026, 12)
        d_hist.dates = [date(2026, 12, d) for d in range(1, 7)]  # Dec 1-6 (6d) + 1 prior day (Nov 30)
        d_hist.start_date = d_hist.dates[0]
        d_hist.end_date = d_hist.dates[-1]
        d_hist.working_rules[("B001", "P001")][0].weekdays[6] = True
        d_hist.shifts = {"MORNING": sh_m}
        d_hist.rest_matrix = {("MORNING", "MORNING"): calculate_rest_hours_between_shifts(sh_m, sh_m)}
        for d in d_hist.dates:
            d_hist.operating_processes[d] = {("B001", "P001")}
            d_hist.daily_coverage[("B001", "P001", d)] = (1, 1, 3.0)
        prior_ctx = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                has_published_history=True,
                boundary_week_prior_days=1,
                boundary_week_prior_accrual_sevenths=1,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=480,  # 8h worked on Nov 30 -> 40h left, 6*7h=42h -> INFEASIBLE!
                boundary_week_prior_weekly_cap_minutes=2880,
            )
        }
        built_hist_infeas = build_roster_model(d_hist, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx)
        self.assertEqual(built_hist_infeas.weekly_capacity_limits_minutes[("E001", 2026, 49)], 2880)
        st_hist_infeas, _ = _check_feasibility(built_hist_infeas)
        self.assertEqual(st_hist_infeas, cp_model.INFEASIBLE)

        # Reducing prior work to 0m makes 6 * 420m = 2520m <= 2880m FEASIBLE and passes independent validator
        prior_ctx["E001"].boundary_week_actual_work_minutes = 0
        built_hist_ok = build_roster_model(d_hist, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx)
        solve_hist_ok = solve_roster_model(built_hist_ok, SolverExecutionConfig(max_time_in_seconds=5.0))
        self.assertIn(solve_hist_ok.status, ("OPTIMAL", "FEASIBLE"))
        val_hist_ok = validate_roster_solution(d_hist, solve_hist_ok, ModelConfig(mode="STRICT"), prior_month_context=prior_ctx)
        self.assertTrue(val_hist_ok.is_valid)
        self.assertEqual(val_hist_ok.verified_weekly_capacity_limits_minutes, built_hist_ok.weekly_capacity_limits_minutes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
