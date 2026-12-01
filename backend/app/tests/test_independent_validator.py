"""Focused tests for Independent Post-Solve Roster Validator (Module 3 Step 6).

Verifies independent first-principles validation across valid STRICT rosters,
every individual hard-constraint violation, multiple simultaneous violations,
DIAGNOSTIC results (never publishable), INFEASIBLE results, cross-month carried
replacement obligations, and incomplete historical boundary data.
"""

from copy import deepcopy
from datetime import date, time
import os
import sys
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.config import settings
from app.solver.data_loader import (
    AbsenceRecord,
    AssignmentData,
    BrandData,
    CoverageRequirementData,
    DataLoaderWarning,
    HistoricalShiftData,
    PublicHolidayData,
    ShiftData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    load_scheduling_data,
)
from app.solver.independent_validator import (
    IndependentValidationResult,
    validate_roster_solution,
)
from app.solver.lexicographic_solver import (
    ExtractedProcessAssignment,
    SolverExecutionConfig,
    solve_roster_model,
)
from app.solver.model_builder import (
    ModelConfig,
    PendingReplacementOffObligation,
    PriorMonthEmployeeContext,
    build_roster_model,
)
from app.tests.test_pre_solver_validator import build_valid_fixture


def _build_strict_feasible_dec2026(req_hours: float = 3.0):
    """Build a valid 1-employee Dec 2026 fixture with FIXED Friday, Dec 11 leave, and Dec 25 holiday."""
    data = build_valid_fixture(2026, 12)
    req_mins = int(round(req_hours * 60))
    data.coverage_requirements[("B001", "P001")][0].required_hours_per_employee = req_hours
    data.coverage_requirements[("B001", "P001")][0].required_minutes_per_employee = req_mins

    # Configure raw working_rules consistently: Mon-Sat (except Fri) open Dec 1-30; Dec 31 closed
    wr_main = data.working_rules[("B001", "P001")][0]
    wr_main.weekdays[4] = False
    wr_main.effective_to = date(2026, 12, 30)
    wr_dec31 = WorkingRuleData(
        "WR_DEC31_CLOSED",
        "B001",
        "P001",
        {0: False, 1: False, 2: False, 3: False, 4: False, 5: False, 6: False},
        "CLOSED",
        date(2026, 12, 31),
        None,
    )
    data.working_rules[("B001", "P001")] = [wr_main, wr_dec31]

    for d in data.dates:
        if d.weekday() in (4, 6) or d == date(2026, 12, 31):
            data.operating_processes[d] = set()
        else:
            data.daily_coverage[("B001", "P001", d)] = (1, 1, req_hours)

    cap = data.capacities["E001"]
    data.capacity_records["E001"] = [cap]
    data.daily_capacity = {("E001", d): cap for d in data.dates}

    pol = WeeklyOffPolicyData("WOP1", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True)
    data.weekly_off_policies["E001"] = pol
    data.weekly_off_policy_records["E001"] = [pol]
    data.daily_weekly_off_policy = {("E001", d): pol for d in data.dates}
    data.absences[("E001", date(2026, 12, 11))] = AbsenceRecord(
        "E001", date(2026, 12, 11), "LEAVE", "LR001", "leave_requests"
    )
    data.public_holidays[date(2026, 12, 25)] = PublicHolidayData(
        "H001", "Christmas", date(2026, 12, 25), "IN-MH"
    )
    return data


class TestIndependentValidator(unittest.TestCase):
    """Step 6 independent roster validation test suite."""

    def test_01_valid_strict_roster_passed_and_publishable(self):
        """Valid STRICT roster passes independent validation (PASSED cleanly without warnings, and PASSED_WITH_WARNINGS on cold start)."""
        data = _build_strict_feasible_dec2026()
        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        solve_res = solve_roster_model(built, SolverExecutionConfig(max_time_in_seconds=10.0))

        # Step 5 always starts non-publishable until Step 6 runs
        self.assertFalse(solve_res.is_publishable)

        # Clean history -> PASSED (0 errors, 0 warnings), publishable=True
        val_clean = validate_roster_solution(
            data,
            solve_res,
            ModelConfig(mode="STRICT"),
            employee_qualifications={"E001": {"P001"}},
        )
        self.assertIsInstance(val_clean, IndependentValidationResult)
        self.assertTrue(val_clean.is_valid)
        self.assertTrue(val_clean.is_publishable)
        self.assertEqual(val_clean.validation_status, "PASSED")
        self.assertEqual(val_clean.error_count, 0)
        self.assertEqual(val_clean.warning_count, 0)
        self.assertIn("E001", val_clean.verified_weekly_off_ledgers)

        # Cold-start missing history warning -> PASSED_WITH_WARNINGS, still valid & publishable
        data_cold = deepcopy(data)
        data_cold.warnings.append(
            DataLoaderWarning(
                code="HISTORICAL_REST_DATA_MISSING",
                severity="WARNING",
                message="Previous month roster unpublished.",
            )
        )
        val_cold = validate_roster_solution(
            data_cold, solve_res, ModelConfig(mode="STRICT"), employee_qualifications={"E001": {"P001"}}
        )
        self.assertTrue(val_cold.is_valid)
        self.assertTrue(val_cold.is_publishable)
        self.assertEqual(val_cold.validation_status, "PASSED_WITH_WARNINGS")
        self.assertGreaterEqual(val_cold.warning_count, 1)
        self.assertIn("HISTORICAL_REST_DATA_MISSING", val_cold.warning_codes)

    def test_02_individual_constraint_violations_reject_spoofed_optimal_strict_result(self):
        """Every single hard constraint violation is caught independently regardless of solver.status='OPTIMAL'."""
        base_data = _build_strict_feasible_dec2026()
        base_built = build_roster_model(base_data, ModelConfig(mode="STRICT"))
        base_solve = solve_roster_model(base_built, SolverExecutionConfig(max_time_in_seconds=10.0))
        self.assertEqual(base_solve.status, "OPTIMAL")

        # 1. Missing qualification
        res_unqual = validate_roster_solution(
            base_data, base_solve, ModelConfig(mode="STRICT"), employee_qualifications={"E001": set()}
        )
        self.assertFalse(res_unqual.is_valid)
        self.assertFalse(res_unqual.is_publishable)
        self.assertIn("UNQUALIFIED_PROCESS_ASSIGNMENT", res_unqual.error_codes)

        # 2. Expired / ineligible assignment on Dec 10
        d_inelig = deepcopy(base_data)
        d_inelig.assignments[0].valid_to = date(2026, 12, 9)
        res_inelig = validate_roster_solution(d_inelig, base_solve, ModelConfig(mode="STRICT"))
        self.assertFalse(res_inelig.is_valid)
        self.assertIn("INELIGIBLE_PROCESS_ASSIGNMENT", res_inelig.error_codes)

        # 3. Assignment on closed process & overstaffing / duplicate headcount check
        s_closed = deepcopy(base_solve)
        ds_dec4 = next(ds for ds in s_closed.day_schedules if ds.work_date == date(2026, 12, 4))
        ds_dec4.status = "WORK"
        ds_dec4.shift_id = "SH001"
        ds_dec4.assigned_minutes = 180
        s_closed.assignments.append(
            ExtractedProcessAssignment("E001", date(2026, 12, 4), "B001", "P001", "SH001", "WORK", 3.0, 180, False, "PRIMARY")
        )
        res_closed = validate_roster_solution(base_data, s_closed, ModelConfig(mode="STRICT"))
        self.assertFalse(res_closed.is_valid)
        self.assertIn("ASSIGNMENT_ON_CLOSED_PROCESS", res_closed.error_codes)
        self.assertIn("FIXED_WEEKLY_OFF_VIOLATION", res_closed.error_codes)

        # 4. Understaffed STRICT & duplicate assignment must not mask shortage
        s_dup = deepcopy(base_solve)
        s_dup.assignments = [a for a in s_dup.assignments if a.work_date != date(2026, 12, 1)]
        ds_dec1 = next(ds for ds in s_dup.day_schedules if ds.work_date == date(2026, 12, 1))
        ds_dec1.status = "UNSCHEDULED"
        ds_dec1.shift_id = None
        ds_dec1.assigned_minutes = 0
        # Inject duplicate Dec 2 assignment as decoy; Dec 1 remains understaffed (0 < 1)
        dup_dec2 = deepcopy(next(a for a in s_dup.assignments if a.work_date == date(2026, 12, 2)))
        s_dup.assignments.append(dup_dec2)
        res_dup = validate_roster_solution(base_data, s_dup, ModelConfig(mode="STRICT"))
        self.assertFalse(res_dup.is_valid)
        self.assertIn("DUPLICATE_PROCESS_ASSIGNMENT", res_dup.error_codes)
        self.assertIn("COVERAGE_UNDERSTAFFED", res_dup.error_codes)

        # 5. Ordinary-day HOLIDAY status violation
        s_hol = deepcopy(base_solve)
        ds_dec2 = next(ds for ds in s_hol.day_schedules if ds.work_date == date(2026, 12, 2))
        ds_dec2.status = "HOLIDAY"
        ds_dec2.shift_id = None
        res_hol = validate_roster_solution(base_data, s_hol, ModelConfig(mode="STRICT"))
        self.assertIn("HOLIDAY_STATUS_ON_NON_HOLIDAY", res_hol.error_codes)

        # 6. Approved leave violation
        s_abs = deepcopy(base_solve)
        ds_dec11 = next(ds for ds in s_abs.day_schedules if ds.work_date == date(2026, 12, 11))
        ds_dec11.status = "WEEKLY_OFF"
        res_abs = validate_roster_solution(base_data, s_abs, ModelConfig(mode="STRICT"))
        self.assertIn("ABSENCE_CONSTRAINT_VIOLATION", res_abs.error_codes)

        # 7. Auto-approved replacement off prohibited & missing replacement requirement
        s_comp = deepcopy(base_solve)
        s_comp.replacement_off_requirements[0].auto_approved_comp_off = True
        s_comp.replacement_off_requirements[0].status = "APPROVED"
        res_comp = validate_roster_solution(base_data, s_comp, ModelConfig(mode="STRICT"))
        self.assertFalse(res_comp.is_publishable)
        self.assertIn("AUTO_APPROVED_REPLACEMENT_OFF_PROHIBITED", res_comp.error_codes)

        # 8. Daily & Weekly capacity exceeded
        d_cap = deepcopy(base_data)
        d_cap.capacity_records["E001"][0].max_hours_per_day = 6.0  # Shift net is 8.0h -> exceeds 6.0h!
        res_cap = validate_roster_solution(d_cap, base_solve, ModelConfig(mode="STRICT"))
        self.assertIn("DAILY_CAPACITY_EXCEEDED", res_cap.error_codes)

        d_wcap = deepcopy(base_data)
        d_wcap.capacity_records["E001"][0].max_hours_per_week = 24.0  # Full-week Mon-Sat 5 shifts * 8h = 40h > 24h!
        res_wcap = validate_roster_solution(d_wcap, base_solve, ModelConfig(mode="STRICT"))
        self.assertIn("WEEKLY_CAPACITY_EXCEEDED", res_wcap.error_codes)

        # 9. Workload > shift net minutes & multi-brand limit exceeded
        d_wl = deepcopy(base_data)
        d_wl.coverage_requirements[("B001", "P001")][0].required_minutes_per_employee = 600  # 10h > 8h net
        res_wl = validate_roster_solution(d_wl, base_solve, ModelConfig(mode="STRICT"))
        self.assertIn("WORKLOAD_EXCEEDS_SHIFT_NET_MINUTES", res_wl.error_codes)

        # 10. Multi-brand cap breach (strict SINGLE-BRAND IMMERSION config on a 2-brand roster)
        d_mb = deepcopy(base_data)
        d_mb.brands["B002"] = BrandData("B002", "BR2", "Brand 2", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
        d_mb.assignments.append(
            AssignmentData("ASG2", "E001", "B002", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True)
        )
        d_mb.eligible_brand_processes["E001"].add(("B002", "P001"))
        d_mb.working_rules[("B002", "P001")] = [deepcopy(r) for r in d_mb.working_rules[("B001", "P001")]]
        for r in d_mb.working_rules[("B002", "P001")]:
            r.brand_id = "B002"
            r.working_rule_id = f"B2_{r.working_rule_id}"
        d_mb.coverage_requirements[("B002", "P001")] = [deepcopy(d_mb.coverage_requirements[("B001", "P001")][0])]
        d_mb.coverage_requirements[("B002", "P001")][0].brand_id = "B002"
        d_mb.coverage_requirements[("B002", "P001")][0].coverage_requirement_id = "COV_B2"
        for d in d_mb.dates:
            d_mb.daily_eligibility[("E001", d)].add(("B002", "P001"))
            d_mb.daily_coverage[("B002", "P001", d)] = (1, 1, 3.0)
            if d.weekday() not in (4, 6) and d != date(2026, 12, 31) and d != date(2026, 12, 25):
                d_mb.operating_processes[d].add(("B002", "P001"))
        mb_built = build_roster_model(d_mb, ModelConfig(mode="STRICT", allow_multi_brand_per_shift=True))
        mb_solve = solve_roster_model(mb_built, SolverExecutionConfig(max_time_in_seconds=10.0))
        res_mb_viol = validate_roster_solution(
            d_mb, mb_solve, ModelConfig(mode="STRICT", allow_multi_brand_per_shift=False)
        )
        self.assertFalse(res_mb_viol.is_valid)
        self.assertIn("MULTI_BRAND_LIMIT_EXCEEDED", res_mb_viol.error_codes)

        # 11. Consecutive shift rest violation & Day 0 boundary rest violation
        d_rest = deepcopy(base_data)
        sh_morn = ShiftData("SH_MORN", "MORN", "Morning", time(8, 0), time(16, 0), 60, 480, 420, 7.0, True)
        sh_eve = ShiftData("SH_EVE", "EVE", "Evening", time(14, 0), time(22, 0), 60, 480, 420, 7.0, True)
        d_rest.shifts["SH_MORN"] = sh_morn
        d_rest.shifts["SH_EVE"] = sh_eve
        d_rest.day_0_shifts["E001"] = HistoricalShiftData("E001", date(2026, 11, 30), "SH_EVE", time(22, 0), "WORK")
        s_rest = deepcopy(base_solve)
        # Day 1 receives Morning (22:00 -> 08:00 = 10h < 11h), Day 2 Evening -> Day 3 Morning (10h < 11h)
        for ds in s_rest.day_schedules:
            if ds.work_date == date(2026, 12, 1):
                ds.shift_id = "SH_MORN"
                for a in s_rest.assignments:
                    if a.work_date == date(2026, 12, 1):
                        a.shift_id = "SH_MORN"
            elif ds.work_date == date(2026, 12, 2):
                ds.shift_id = "SH_EVE"
                for a in s_rest.assignments:
                    if a.work_date == date(2026, 12, 2):
                        a.shift_id = "SH_EVE"
            elif ds.work_date == date(2026, 12, 3):
                ds.shift_id = "SH_MORN"
                for a in s_rest.assignments:
                    if a.work_date == date(2026, 12, 3):
                        a.shift_id = "SH_MORN"
        res_rest = validate_roster_solution(d_rest, s_rest, ModelConfig(mode="STRICT"))
        self.assertIn("BOUNDARY_SHIFT_REST_VIOLATION", res_rest.error_codes)
        self.assertIn("INSUFFICIENT_SHIFT_REST", res_rest.error_codes)

        # 12. Missing day schedule structural error
        s_missing = deepcopy(base_solve)
        s_missing.day_schedules = [ds for ds in s_missing.day_schedules if ds.work_date != date(2026, 12, 20)]
        res_missing = validate_roster_solution(base_data, s_missing, ModelConfig(mode="STRICT"))
        self.assertIn("MISSING_DAY_SCHEDULE", res_missing.error_codes)

    def test_03_multiple_simultaneous_violations_aggregated_together(self):
        """Multiple independent violations in one roster are all surfaced with accurate counts and non-publishable result."""
        data = _build_strict_feasible_dec2026()
        solve_res = solve_roster_model(
            build_roster_model(data, ModelConfig(mode="STRICT")),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        # Inject 4 distinct simultaneous violations:
        # (a) Qualification gap, (b) missing day schedule, (c) non-holiday HOLIDAY status, (d) auto-approved replacement
        tampered = deepcopy(solve_res)
        tampered.day_schedules = [ds for ds in tampered.day_schedules if ds.work_date != date(2026, 12, 31)]
        ds_dec2 = next(ds for ds in tampered.day_schedules if ds.work_date == date(2026, 12, 2))
        ds_dec2.status = "HOLIDAY"
        ds_dec2.shift_id = None
        tampered.replacement_off_requirements[0].auto_approved_comp_off = True

        val = validate_roster_solution(
            data, tampered, ModelConfig(mode="STRICT"), employee_qualifications={"E001": set()}
        )
        self.assertFalse(val.is_valid)
        self.assertFalse(val.is_publishable)
        self.assertEqual(val.validation_status, "FAILED")
        self.assertGreaterEqual(val.error_count, 4)
        self.assertTrue(
            {
                "MISSING_DAY_SCHEDULE",
                "HOLIDAY_STATUS_ON_NON_HOLIDAY",
                "AUTO_APPROVED_REPLACEMENT_OFF_PROHIBITED",
                "UNQUALIFIED_PROCESS_ASSIGNMENT",
            }.issubset(val.error_codes)
        )

    def test_04_diagnostic_rosters_never_publishable_live_and_zero_shortage(self):
        """DIAGNOSTIC results are always non-publishable (both zero-shortage and live DB with shortages)."""
        # Case A: Zero-shortage valid DIAGNOSTIC roster -> is_valid=True, PASSED_WITH_WARNINGS, is_publishable=False
        data_ok = _build_strict_feasible_dec2026()
        diag_ok_solve = solve_roster_model(
            build_roster_model(data_ok, ModelConfig(mode="DIAGNOSTIC")),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        val_diag_ok = validate_roster_solution(data_ok, diag_ok_solve, ModelConfig(mode="DIAGNOSTIC"))
        self.assertTrue(val_diag_ok.is_valid)
        self.assertFalse(val_diag_ok.is_publishable)
        self.assertEqual(val_diag_ok.validation_status, "PASSED_WITH_WARNINGS")
        self.assertIn("DIAGNOSTIC_MODE_NOT_PUBLISHABLE", val_diag_ok.warning_codes)

        # Case B: Understaffed fixture -> STRICT INFEASIBLE + DIAGNOSTIC shortages fail independent publishability
        data_short = _build_strict_feasible_dec2026()
        data_short.coverage_requirements[("B001", "P001")][0].minimum_staff = 2
        data_short.coverage_requirements[("B001", "P001")][0].maximum_staff = 2
        for d_op in data_short.dates:
            if ("B001", "P001") in data_short.operating_processes.get(d_op, set()):
                data_short.daily_coverage[("B001", "P001", d_op)] = (2, 2, 3.0)

        strict_fail = solve_roster_model(build_roster_model(data_short, ModelConfig(mode="STRICT")))
        val_strict_fail = validate_roster_solution(data_short, strict_fail, ModelConfig(mode="STRICT"))
        self.assertFalse(val_strict_fail.is_valid)
        self.assertFalse(val_strict_fail.is_publishable)
        self.assertIn("NO_VALID_ROSTER_SOLUTION", val_strict_fail.error_codes)

        diag_short_solve = solve_roster_model(
            build_roster_model(data_short, ModelConfig(mode="DIAGNOSTIC")),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        val_diag_short = validate_roster_solution(data_short, diag_short_solve, ModelConfig(mode="DIAGNOSTIC"))
        self.assertFalse(val_diag_short.is_valid)
        self.assertFalse(val_diag_short.is_publishable)
        self.assertIn("COVERAGE_UNDERSTAFFED", val_diag_short.error_codes)
        self.assertNotIn("DIAGNOSTIC_SHORTAGE_MISMATCH", val_diag_short.error_codes)
        self.assertIn("DIAGNOSTIC_MODE_NOT_PUBLISHABLE", val_diag_short.warning_codes)

        # Case C: Live PostgreSQL Dec 2026 -> STRICT passes valid/publishable; DIAGNOSTIC stays non-publishable
        engine = create_engine(settings.DATABASE_URL)
        with Session(engine) as session:
            db_data = load_scheduling_data(session, 2026, 12)
        engine.dispose()

        strict_db_solve = solve_roster_model(
            build_roster_model(db_data, ModelConfig(mode="STRICT", max_brands_per_employee_per_day=2)),
            SolverExecutionConfig(max_time_in_seconds=25.0, stage_time_limits={1: 10.0, 2: 10.0, 3: 3.0, 4: 2.0}, num_workers=8),
        )
        val_strict_db = validate_roster_solution(
            db_data, strict_db_solve, ModelConfig(mode="STRICT", max_brands_per_employee_per_day=2)
        )
        self.assertTrue(val_strict_db.is_valid)
        self.assertTrue(val_strict_db.is_publishable)
        self.assertEqual(val_strict_db.error_count, 0)

        diag_db_solve = solve_roster_model(
            build_roster_model(db_data, ModelConfig(mode="DIAGNOSTIC")),
            SolverExecutionConfig(
                max_time_in_seconds=12.0,
                stage_time_limits={0: 6.0, 1: 1.5, 2: 1.5, 3: 1.5, 4: 1.5},
                num_workers=8,
            ),
        )
        val_diag_db = validate_roster_solution(db_data, diag_db_solve, ModelConfig(mode="DIAGNOSTIC"))
        self.assertTrue(val_diag_db.is_valid)
        self.assertFalse(val_diag_db.is_publishable)
        self.assertIn("DIAGNOSTIC_MODE_NOT_PUBLISHABLE", val_diag_db.warning_codes)

    def test_05_month_boundary_carried_obligations_and_incomplete_history(self):
        """Cross-month carried replacement obligations and incomplete boundary capacity are checked independently."""
        # Month 1 (Dec 2026) -> pending Christmas replacement obligation + CF=3/7
        data_dec = _build_strict_feasible_dec2026()
        built_dec = build_roster_model(data_dec, ModelConfig(mode="STRICT"))
        dec_req = built_dec.replacement_off_requirements[0]

        # Month 2 (Jan 2027) carrying obligation cleanly + verified boundary history -> valid & publishable
        data_jan = build_valid_fixture(2027, 1)
        ctx_verified = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                carry_forward_sevenths=3,
                boundary_week_prior_days=4,
                boundary_week_prior_accrual_sevenths=4,
                boundary_week_actual_offs=0,
                boundary_week_actual_work_minutes=4 * 8 * 60,
                boundary_week_prior_weekly_cap_minutes=48 * 60,
                has_published_history=True,
                carried_pending_replacement_offs=[
                    PendingReplacementOffObligation(
                        employee_id="E001",
                        holiday_date=dec_req.holiday_date,
                        holiday_id=dec_req.holiday_id,
                        holiday_name=dec_req.holiday_name,
                    )
                ],
            )
        }
        jan_solve = solve_roster_model(
            build_roster_model(data_jan, ModelConfig(mode="STRICT"), prior_month_context=ctx_verified),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        val_jan_ok = validate_roster_solution(
            data_jan, jan_solve, ModelConfig(mode="STRICT"), prior_month_context=ctx_verified
        )
        self.assertTrue(val_jan_ok.is_valid)
        self.assertTrue(val_jan_ok.is_publishable)
        self.assertEqual(val_jan_ok.verified_weekly_off_ledgers["E001"].carried_pending_replacement_offs_count, 1)

        # Dropping the carried obligation from solver result must fail independent validation
        jan_missing_carried = deepcopy(jan_solve)
        jan_missing_carried.replacement_off_requirements = []
        val_missing = validate_roster_solution(
            data_jan, jan_missing_carried, ModelConfig(mode="STRICT"), prior_month_context=ctx_verified
        )
        self.assertFalse(val_missing.is_valid)
        self.assertIn("MISSING_REPLACEMENT_OFF_REQUIREMENT", val_missing.error_codes)

        # Incomplete historical weekly capacity -> warns HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED cleanly
        ctx_incomplete = deepcopy(ctx_verified)
        ctx_incomplete["E001"].boundary_week_prior_weekly_cap_minutes = None
        jan_inc_solve = solve_roster_model(
            build_roster_model(data_jan, ModelConfig(mode="STRICT"), prior_month_context=ctx_incomplete),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        val_inc = validate_roster_solution(
            data_jan, jan_inc_solve, ModelConfig(mode="STRICT"), prior_month_context=ctx_incomplete
        )
        self.assertTrue(val_inc.is_valid)
        self.assertEqual(val_inc.validation_status, "PASSED_WITH_WARNINGS")
        self.assertIn("HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED", val_inc.warning_codes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
