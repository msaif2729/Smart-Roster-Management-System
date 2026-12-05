"""Focused Phase 3 tests for Independent V2 Roster Solution Validator."""

import copy
from datetime import date, time
import os
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.solver_v2.cp_solver import (
    ExtractedDaySchedule,
    ExtractedProcessAssignment,
    ProposedReplacementOffRequirement,
    V2PreferenceOutcome,
    V2SolverConfig,
    solve_v2_roster,
)
from app.solver_v2.data_loader import (
    AbsenceRecord,
    CapacityData,
    HistoricalShiftData,
    PublicHolidayData,
    WeeklyOffPolicyData,
    WeeklyOffPreferenceData,
    load_v2_scheduling_data,
)
from app.solver_v2.validator import validate_v2_roster_solution
from app.tests.test_solver_v2_phase2 import (
    _add_assignment,
    _add_open_rule_and_coverage,
    _make_minimal_data,
)


class TestSolverV2Phase3Validator(unittest.TestCase):
    def test_01_valid_strict_roster_passes_cleanly_and_diagnostic_never_publishable(self) -> None:
        """Valid STRICT roster passes PASSED; 0-shortage DIAGNOSTIC stays non-publishable."""
        dates = [date(2026, 12, d) for d in range(7, 14)]
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", min_staff=1, max_staff=1, hours=3.0)

        strict_res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        strict_val = validate_v2_roster_solution(data, strict_res, V2SolverConfig(mode="STRICT"))
        self.assertTrue(strict_val.is_valid)
        self.assertTrue(strict_val.is_publishable)
        self.assertEqual(strict_val.validation_status, "PASSED")
        self.assertEqual(strict_val.error_count, 0)

        diag_res = solve_v2_roster(data, V2SolverConfig(mode="DIAGNOSTIC"))
        diag_val = validate_v2_roster_solution(data, diag_res, V2SolverConfig(mode="DIAGNOSTIC"))
        self.assertTrue(diag_val.is_valid)
        self.assertFalse(diag_val.is_publishable)
        self.assertEqual(diag_val.validation_status, "PASSED_WITH_WARNINGS")

    def test_02_missing_and_duplicate_employee_date_records_rejected(self) -> None:
        """Validator rejects missing or duplicate employee-date rows even with status=OPTIMAL."""
        dates = [date(2026, 12, d) for d in range(7, 14)]
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0)
        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))

        spoof_missing = copy.deepcopy(res)
        spoof_missing.day_schedules.pop()
        val_m = validate_v2_roster_solution(data, spoof_missing)
        self.assertFalse(val_m.is_valid)
        self.assertFalse(val_m.is_publishable)
        self.assertIn("MISSING_EMPLOYEE_DAY_SCHEDULE", val_m.error_codes)

        spoof_dup = copy.deepcopy(res)
        spoof_dup.day_schedules.append(copy.deepcopy(spoof_dup.day_schedules[0]))
        val_d = validate_v2_roster_solution(data, spoof_dup)
        self.assertFalse(val_d.is_valid)
        self.assertIn("DUPLICATE_DAY_SCHEDULE", val_d.error_codes)

    def test_03_coverage_shortage_and_excess_rejected_in_both_modes(self) -> None:
        """Any mandatory coverage shortage or maximum_staff excess produces a blocking error."""
        dates = [date(2026, 12, d) for d in range(7, 14)]
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0)

        # Spoofed STRICT removal of one assignment -> COVERAGE_SHORTAGE_HEADCOUNT
        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        spoof_short = copy.deepcopy(res)
        dropped = spoof_short.assignments.pop(0)
        for ds in spoof_short.day_schedules:
            if ds.employee_id == dropped.employee_id and ds.work_date == dropped.work_date:
                ds.status = "UNSCHEDULED"
                ds.shift_id = None
        val_short = validate_v2_roster_solution(data, spoof_short)
        self.assertFalse(val_short.is_valid)
        self.assertFalse(val_short.is_publishable)
        self.assertIn("COVERAGE_SHORTAGE_HEADCOUNT", val_short.error_codes)

        # Even in DIAGNOSTIC mode, real coverage shortage is a blocking validation error
        data.absences[("E001", date(2026, 12, 10))] = AbsenceRecord("E001", date(2026, 12, 10), "LEAVE", "LR1", "leave_requests")
        data.absences[("E002", date(2026, 12, 10))] = AbsenceRecord("E002", date(2026, 12, 10), "LEAVE", "LR2", "leave_requests")
        diag_short = solve_v2_roster(data, V2SolverConfig(mode="DIAGNOSTIC"))
        val_diag = validate_v2_roster_solution(data, diag_short, V2SolverConfig(mode="DIAGNOSTIC"))
        self.assertFalse(val_diag.is_valid)
        self.assertFalse(val_diag.is_publishable)
        self.assertIn("COVERAGE_SHORTAGE_HEADCOUNT", val_diag.error_codes)

    def test_04_unqualified_ineligible_and_closed_process_allocations_rejected(self) -> None:
        """Unqualified allocations, ineligible assignments, and closed calendar days fail validation."""
        dates = [date(2026, 12, d) for d in range(7, 14)]
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0)
        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))

        # Pass stripped qualifications into validator -> must catch UNQUALIFIED_PROCESS_ASSIGNMENT
        bad_quals = {"E001": set(), "E002": {"P001"}}
        val_q = validate_v2_roster_solution(data, res, employee_qualifications=bad_quals)
        self.assertFalse(val_q.is_valid)
        self.assertIn("UNQUALIFIED_PROCESS_ASSIGNMENT", val_q.error_codes)

        # Inject ineligible B002/P002 allocation on an existing WORK schedule
        spoof_inelig = copy.deepcopy(res)
        wk_ds = next(ds for ds in spoof_inelig.day_schedules if ds.status == "WORK")
        spoof_inelig.assignments.append(
            ExtractedProcessAssignment(
                employee_id=wk_ds.employee_id,
                work_date=wk_ds.work_date,
                brand_id="B002",
                process_id="P002",
                shift_id=wk_ds.shift_id or "SH001",
                assigned_hours=1.0,
                assigned_minutes=60,
                assignment_role="PRIMARY",
            )
        )
        val_i = validate_v2_roster_solution(data, spoof_inelig)
        self.assertFalse(val_i.is_valid)
        self.assertIn("INELIGIBLE_PROCESS_ASSIGNMENT", val_i.error_codes)
        self.assertIn("ASSIGNMENT_ON_CLOSED_PROCESS", val_i.error_codes)

    def test_05_capacity_packing_weekly_cap_and_shift_rest_violations_rejected(self) -> None:
        """Daily cap, weekly cap, packing overflow, and rest violations fail independently."""
        dates = [date(2026, 12, d) for d in range(7, 14)]
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0)
        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))

        # Daily capacity lowered below shift net hours
        low_cap_data = copy.deepcopy(data)
        for d in dates:
            low_cap_data.daily_capacity[("E001", d)] = CapacityData("C_LOW", "E001", 6.0, 48.0, 11.0, dates[0], dates[-1])
        val_dc = validate_v2_roster_solution(low_cap_data, res)
        self.assertFalse(val_dc.is_valid)
        self.assertIn("DAILY_CAPACITY_EXCEEDED", val_dc.error_codes)

        # Weekly capacity lowered strictly below an employee's worked weekly hours (keeping daily cap = 8h)
        low_wk_data = copy.deepcopy(data)
        worked_emp = next(ds.employee_id for ds in res.day_schedules if ds.status == "WORK")
        for d in dates:
            low_wk_data.daily_capacity[(worked_emp, d)] = CapacityData(
                "C_WK", worked_emp, 8.0, 6.0, 11.0, dates[0], dates[-1]
            )
        val_wc = validate_v2_roster_solution(low_wk_data, res)
        self.assertFalse(val_wc.is_valid)
        self.assertIn("WEEKLY_CAPACITY_EXCEEDED", val_wc.error_codes)

        # Shift workload packing violation: make B001/P001 require 8h inside a 7h MORNING shift
        pack_data = copy.deepcopy(data)
        spoof_pack = copy.deepcopy(res)
        first_wk_ds = next(ds for ds in spoof_pack.day_schedules if ds.status == "WORK")
        first_wk_ds.shift_id = "SH002"  # 7h net
        for asg in spoof_pack.assignments:
            if asg.employee_id == first_wk_ds.employee_id and asg.work_date == first_wk_ds.work_date:
                asg.shift_id = "SH002"
                asg.assigned_hours = 8.0
                asg.assigned_minutes = 480
                pack_data.daily_coverage[(asg.brand_id, asg.process_id, asg.work_date)] = (1, 1, 8.0)
        val_pk = validate_v2_roster_solution(pack_data, spoof_pack)
        self.assertFalse(val_pk.is_valid)
        self.assertIn("SHIFT_WORKLOAD_PACKING_EXCEEDED", val_pk.error_codes)

        # Shift rest violation: inject EVENING -> MORNING across two consecutive WORK days
        spoof_rest = copy.deepcopy(res)
        worked_dates_by_emp = {}
        for ds in spoof_rest.day_schedules:
            if ds.status == "WORK":
                worked_dates_by_emp.setdefault(ds.employee_id, []).append(ds)
        target_pair = None
        for eid, ds_list in worked_dates_by_emp.items():
            ds_sorted = sorted(ds_list, key=lambda x: x.work_date)
            for a, b in zip(ds_sorted, ds_sorted[1:]):
                if (b.work_date - a.work_date).days == 1:
                    target_pair = (eid, a, b)
                    break
            if target_pair:
                break
        self.assertIsNotNone(target_pair)
        eid_r, ds_a, ds_b = target_pair
        ds_a.shift_id = "SH003"  # EVENING (22:00)
        ds_b.shift_id = "SH002"  # MORNING (08:00) -> 10h < 11h
        for asg in spoof_rest.assignments:
            if asg.employee_id == eid_r and asg.work_date == ds_a.work_date:
                asg.shift_id = "SH003"
            if asg.employee_id == eid_r and asg.work_date == ds_b.work_date:
                asg.shift_id = "SH002"
        val_rest = validate_v2_roster_solution(data, spoof_rest)
        self.assertFalse(val_rest.is_valid)
        self.assertIn("INSUFFICIENT_SHIFT_REST", val_rest.error_codes)

        # Day 0 EVENING -> Day 1 MORNING rest check
        day0_emp = next(ds.employee_id for ds in res.day_schedules if ds.work_date == dates[0] and ds.status == "WORK")
        day0_data = copy.deepcopy(data)
        day0_data.day_0_shifts[day0_emp] = HistoricalShiftData(day0_emp, date(2026, 12, 6), "SH003", time(22, 0), "WORK")
        spoof_d0 = copy.deepcopy(res)
        for ds in spoof_d0.day_schedules:
            if ds.employee_id == day0_emp and ds.work_date == dates[0]:
                ds.shift_id = "SH002"
        for asg in spoof_d0.assignments:
            if asg.employee_id == day0_emp and asg.work_date == dates[0]:
                asg.shift_id = "SH002"
        val_d0 = validate_v2_roster_solution(day0_data, spoof_d0)
        self.assertFalse(val_d0.is_valid)
        self.assertIn("INSUFFICIENT_SHIFT_REST_DAY_1", val_d0.error_codes)

    def test_06_weekly_off_absence_replacement_off_and_preference_spoof_rejected(self) -> None:
        """Weekly-off violations, absence leaks, bad replacement offs, and spoofed preference outcomes fail."""
        dates = [date(2026, 12, d) for d in range(21, 28)]  # Mon Dec 21 .. Sun Dec 27
        data = _make_minimal_data(dates, num_emps=2)
        data.public_holidays[date(2026, 12, 25)] = PublicHolidayData("H022", "Christmas", date(2026, 12, 25), "IN-MH")
        pol_fri = WeeklyOffPolicyData("WOP1", "E001", 1, 1, "FIXED", [4], dates[0], dates[-1], True, "EXPLICIT_POLICY")
        data.weekly_off_policies["E001"] = pol_fri
        data.weekly_off_policy_records["E001"] = [pol_fri]
        # E002 inherits scheduling_defaults (1..2 FLEXIBLE) via empty explicit records
        data.weekly_off_policy_records["E002"] = []
        for d in dates:
            data.daily_weekly_off_policy[("E001", d)] = pol_fri
        data.absences[("E002", date(2026, 12, 22))] = AbsenceRecord("E002", date(2026, 12, 22), "LEAVE", "LR1", "leave_requests")
        data.weekly_off_preferences.append(
            WeeklyOffPreferenceData("PRF2", "E002", "PREFERRED_OFF", None, date(2026, 12, 24), 10, [date(2026, 12, 24)])
        )
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0, holiday_policy="CLOSED")

        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        base_val = validate_v2_roster_solution(data, res)
        self.assertTrue(base_val.is_valid)
        self.assertTrue(base_val.is_publishable)

        # 1. Absence leak: mark E002 WEEKLY_OFF on approved leave date Dec 22 -> ABSENCE_VIOLATION
        spoof_abs = copy.deepcopy(res)
        for ds in spoof_abs.day_schedules:
            if ds.employee_id == "E002" and ds.work_date == date(2026, 12, 22):
                ds.status = "WEEKLY_OFF"
        val_abs = validate_v2_roster_solution(data, spoof_abs)
        self.assertFalse(val_abs.is_valid)
        self.assertIn("ABSENCE_VIOLATION", val_abs.error_codes)

        # 2. Replacement-off auto-approved or missing -> blocking errors
        spoof_auto_rep = copy.deepcopy(res)
        spoof_auto_rep.replacement_off_requirements[0].auto_approved_comp_off = True
        val_auto = validate_v2_roster_solution(data, spoof_auto_rep)
        self.assertFalse(val_auto.is_valid)
        self.assertIn("AUTO_APPROVED_REPLACEMENT_OFF_PROHIBITED", val_auto.error_codes)

        spoof_no_rep = copy.deepcopy(res)
        spoof_no_rep.replacement_off_requirements.clear()
        val_norep = validate_v2_roster_solution(data, spoof_no_rep)
        self.assertFalse(val_norep.is_valid)
        self.assertIn("MISSING_REPLACEMENT_OFF_REQUIREMENT", val_norep.error_codes)

        # 3. Weekly-off minimum shortfall: remove E002's weekly off(s) by turning them into WORK/UNSCHEDULED
        spoof_min = copy.deepcopy(res)
        for ds in spoof_min.day_schedules:
            if ds.employee_id == "E002" and ds.status == "WEEKLY_OFF":
                ds.status = "UNSCHEDULED"
        val_min = validate_v2_roster_solution(data, spoof_min)
        self.assertFalse(val_min.is_valid)
        self.assertIn("WEEKLY_OFF_MINIMUM_SHORTFALL", val_min.error_codes)

        # 4. Spoofed preference reporting: solver claims satisfied=False when Dec 24 WAS WEEKLY_OFF (or drops reason)
        spoof_pref = copy.deepcopy(res)
        spoof_pref.preference_outcomes[0] = V2PreferenceOutcome(
            preference_id="PRF2",
            employee_id="E002",
            weekday=None,
            specific_date=date(2026, 12, 24),
            weight=10,
            target_dates=[date(2026, 12, 24)],
            satisfied_dates=[],
            missed_dates=[date(2026, 12, 24)],
            satisfied=False,
            unsatisfied_reasons={},
        )
        val_pref = validate_v2_roster_solution(data, spoof_pref)
        self.assertFalse(val_pref.is_valid)
        self.assertIn("INCORRECT_PREFERENCE_REPORTING", val_pref.error_codes)

    def test_07_live_v2_dev_september_and_december_independent_validation(self) -> None:
        """Independently validate live datastraw_roster_v2_dev Sep & Dec 2026 STRICT + DIAGNOSTIC outputs."""
        db_url = os.environ.get(
            "DATASTRAW_V2_TEST_DB_URL",
            "postgresql+psycopg2://postgres:saif2729@localhost:5432/datastraw_roster_v2_dev",
        )
        engine = create_engine(db_url)
        try:
            with Session(engine) as db:
                for yr, mo in [(2026, 9), (2026, 12)]:
                    data = load_v2_scheduling_data(db, yr, mo, "IN-MH")
                    strict_res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
                    strict_val = validate_v2_roster_solution(data, strict_res, V2SolverConfig(mode="STRICT"))
                    self.assertTrue(strict_val.is_valid)
                    self.assertFalse(strict_val.is_publishable)
                    self.assertEqual(strict_val.validation_status, "PASSED_WITH_WARNINGS")
                    self.assertEqual(strict_val.historical_status, "COLD_START_MISSING")
                    self.assertEqual(strict_val.error_count, 0)
                    self.assertEqual(len(strict_val.verified_preference_outcomes), 10)
                    self.assertEqual(strict_val.verified_preference_outcomes, strict_res.preference_outcomes)

                    diag_res = solve_v2_roster(data, V2SolverConfig(mode="DIAGNOSTIC"))
                    diag_val = validate_v2_roster_solution(data, diag_res, V2SolverConfig(mode="DIAGNOSTIC"))
                    self.assertTrue(diag_val.is_valid)
                    self.assertFalse(diag_val.is_publishable)

                # Confirm zero DB writes
                self.assertEqual(db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), 0)
        finally:
            engine.dispose()
