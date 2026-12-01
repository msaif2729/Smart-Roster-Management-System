"""Focused Phase 2 tests for V2 single-model, single-solve CP-SAT solver & deterministic diagnostics."""

from datetime import date, time
import os
import unittest
from unittest.mock import patch

from ortools.sat.python import cp_model
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.solver_v2.cp_solver import V2SolverConfig, solve_v2_roster
from app.solver_v2.data_loader import (
    AbsenceRecord,
    AssignmentData,
    BrandData,
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    HistoricalShiftData,
    PodData,
    ProcessData,
    PublicHolidayData,
    SchedulingDefaultsData,
    ShiftData,
    V2SchedulingInputData,
    WeeklyOffPolicyData,
    WeeklyOffPreferenceData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    calculate_shift_durations,
    load_v2_scheduling_data,
)


def _make_minimal_data(dates: list[date], num_emps: int = 2) -> V2SchedulingInputData:
    data = V2SchedulingInputData(
        year=dates[0].year,
        month=dates[0].month,
        start_date=dates[0],
        end_date=dates[-1],
        dates=dates,
        scheduling_defaults=SchedulingDefaultsData(1, 2, "FLEXIBLE", True),
    )
    data.pods["POD01"] = PodData("POD01", "POD-A", "Ops", "E001")
    for sid, code, st, et, brk in [
        ("SH001", "GENERAL", time(9, 0), time(18, 0), 60),
        ("SH002", "MORNING", time(8, 0), time(16, 0), 60),
        ("SH003", "EVENING", time(14, 0), time(22, 0), 60),
    ]:
        gm, nm, nh = calculate_shift_durations(st, et, brk)
        data.shifts[sid] = ShiftData(sid, code, code, st, et, brk, gm, nm, nh, True)
    for s1_id, s1 in data.shifts.items():
        for s2_id, s2 in data.shifts.items():
            data.rest_matrix[(s1_id, s2_id)] = calculate_rest_hours_between_shifts(s1, s2)

    data.brands["B001"] = BrandData("B001", "BR-001", "BrandOne", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
    data.brands["B002"] = BrandData("B002", "BR-002", "BrandTwo", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
    data.processes["P001"] = ProcessData("P001", "CS", "Customer Support", 3.0, True)
    data.processes["P002"] = ProcessData("P002", "ACC", "Abandoned Cart", 1.0, True)

    for i in range(1, num_emps + 1):
        eid = f"E{i:03d}"
        data.employees[eid] = EmployeeData(eid, f"EMP-{i:03d}", f"Emp {i}", f"e{i}@example.com", "POD01", 8.0, 48.0)
        cap = CapacityData(f"CAP{i:03d}", eid, 8.0, 48.0, 11.0, dates[0], dates[-1])
        data.capacities[eid] = cap
        data.capacity_records[eid] = [cap]
        pol = WeeklyOffPolicyData(f"WOP{i:03d}", eid, 1, 2, "FLEXIBLE", [], dates[0], dates[-1], True, "EXPLICIT_POLICY")
        data.weekly_off_policies[eid] = pol
        data.weekly_off_policy_records[eid] = [pol]
        data.employee_qualifications[eid] = {"P001", "P002"}
        for d in dates:
            data.daily_capacity[(eid, d)] = cap
            data.daily_weekly_off_policy[(eid, d)] = pol

    return data


def _add_assignment(data: V2SchedulingInputData, asg_id: str, eid: str, bid: str, pid: str, atype: str = "PRIMARY") -> None:
    asg = AssignmentData(asg_id, eid, bid, pid, atype, (atype == "BACKUP"), (atype == "PRIMARY"), 1, data.start_date, data.end_date, True)
    data.assignments.append(asg)
    if data.is_qualified(eid, pid):
        data.eligible_brand_processes.setdefault(eid, set()).add((bid, pid))
        for d in data.dates:
            data.daily_eligibility.setdefault((eid, d), set()).add((bid, pid))
            data.daily_assignment_type[(eid, d, bid, pid)] = atype
    else:
        data.unqualified_assignments.append(asg)


def _add_open_rule_and_coverage(
    data: V2SchedulingInputData,
    bid: str,
    pid: str,
    min_staff: int = 1,
    max_staff: int = 1,
    hours: float = 3.0,
    weekdays: dict[int, bool] | None = None,
    holiday_policy: str = "CLOSED",
) -> None:
    wd = weekdays or {i: True for i in range(7)}
    wr = WorkingRuleData(f"WR_{bid}_{pid}", bid, pid, wd, holiday_policy, data.start_date, data.end_date)
    cov = CoverageRequirementData(f"COV_{bid}_{pid}", bid, pid, min_staff, max_staff, hours, int(hours * 60), data.start_date, data.end_date)
    data.working_rules[(bid, pid)] = [wr]
    data.coverage_requirements[(bid, pid)] = [cov]
    for d in data.dates:
        is_hol = d in data.public_holidays
        if wd[d.weekday()] and (not is_hol or holiday_policy == "WORK"):
            data.operating_processes.setdefault(d, set()).add((bid, pid))
            data.daily_coverage[(bid, pid, d)] = (min_staff, max_staff, hours)


class TestSolverV2Phase2(unittest.TestCase):
    def test_01_single_solve_call_for_strict_feasible_and_infeasible(self) -> None:
        """STRICT mode calls CpSolver.Solve() exactly once in both feasible and infeasible cases."""
        dates = [date(2026, 12, d) for d in range(7, 14)]  # Mon..Sun 7 days
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", min_staff=1, max_staff=1, hours=3.0)

        with patch.object(cp_model.CpSolver, "Solve", autospec=True, wraps=cp_model.CpSolver.Solve) as spy_solve:
            res_ok = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
            self.assertEqual(spy_solve.call_count, 1)
            self.assertEqual(res_ok.solve_calls, 1)
            self.assertTrue(res_ok.solver_feasible)
            self.assertEqual(res_ok.status, "OPTIMAL")

        # Force infeasibility on Dec 10 by marking E001 & E002 unavailable -> zero second solve!
        data.absences[("E001", date(2026, 12, 10))] = AbsenceRecord("E001", date(2026, 12, 10), "LEAVE", "LR1", "leave_requests")
        data.absences[("E002", date(2026, 12, 10))] = AbsenceRecord("E002", date(2026, 12, 10), "LEAVE", "LR2", "leave_requests")
        with patch.object(cp_model.CpSolver, "Solve", autospec=True, wraps=cp_model.CpSolver.Solve) as spy_solve_inf:
            res_inf = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
            self.assertEqual(spy_solve_inf.call_count, 1)
            self.assertEqual(res_inf.solve_calls, 1)
            self.assertEqual(res_inf.status, "INFEASIBLE")
            self.assertFalse(res_inf.has_solution)
            self.assertFalse(res_inf.is_publishable)
            self.assertTrue(any(c.code == "INSUFFICIENT_DAILY_ELIGIBLE_STAFF" for c in res_inf.deterministic_conflicts))

    def test_02_preferences_satisfied_and_overridden_by_mandatory_coverage(self) -> None:
        """Preferred off is granted when feasible; coverage overrides preference & allows alt off day."""
        dates = [date(2026, 12, d) for d in range(7, 14)]  # Mon Dec 7 .. Sun Dec 13
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", min_staff=1, max_staff=1, hours=3.0)

        # Case A: E001 prefers Friday off (weekday=4); E002 is available Friday -> granted!
        data.weekly_off_preferences.append(
            WeeklyOffPreferenceData("PRF1", "E001", "PREFERRED_OFF", 4, None, 10, [date(2026, 12, 11)])
        )
        # Case B: On Wednesday Dec 9, E002 is on APPROVED leave; E001 also prefers Dec 9 off (specific_date).
        # Mandatory coverage on Dec 9 MUST force E001 to WORK Dec 9 and take another off day in the week!
        data.absences[("E002", date(2026, 12, 9))] = AbsenceRecord("E002", date(2026, 12, 9), "LEAVE", "LR9", "leave_requests")
        data.weekly_off_preferences.append(
            WeeklyOffPreferenceData("PRF2", "E001", "PREFERRED_OFF", None, date(2026, 12, 9), 20, [date(2026, 12, 9)])
        )

        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        self.assertTrue(res.solver_feasible)
        self.assertEqual(res.solve_calls, 1)

        sched = {(s.employee_id, s.work_date): s.status for s in res.day_schedules}
        self.assertEqual(sched[("E001", date(2026, 12, 11))], "WEEKLY_OFF")
        self.assertEqual(sched[("E001", date(2026, 12, 9))], "WORK")
        e001_offs = sum(1 for d in dates if sched[("E001", d)] == "WEEKLY_OFF")
        self.assertGreaterEqual(e001_offs, 1)
        self.assertLessEqual(e001_offs, 2)

        by_pref = {p.preference_id: p for p in res.preference_outcomes}
        self.assertTrue(by_pref["PRF1"].satisfied)
        self.assertFalse(by_pref["PRF2"].satisfied)
        self.assertIn("COVERAGE_REQUIRED_CONFLICT", by_pref["PRF2"].unsatisfied_reasons["2026-12-09"])

    def test_03_defaults_override_max_zero_and_partial_weeks(self) -> None:
        """Explicit policies override defaults; max=0 is preserved (not truthiness-dropped); partial weeks don't force offs."""
        # 3-day Mon..Wed partial slice (Dec 28..30)
        dates = [date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)]
        data = _make_minimal_data(dates, num_emps=2)
        # E001 keeps explicit 0/0 FLEXIBLE (testing explicit None check vs 0!)
        pol_zero = WeeklyOffPolicyData("WZERO", "E001", 0, 0, "FLEXIBLE", [], dates[0], dates[-1], True, "EXPLICIT_POLICY")
        # E002 uses inherited SCHEDULING_DEFAULTS (min=1, max=2, FLEXIBLE)
        pol_dfl = WeeklyOffPolicyData(None, "E002", 1, 2, "FLEXIBLE", [], dates[0], dates[-1], True, "SCHEDULING_DEFAULTS")
        data.weekly_off_policies["E001"] = pol_zero
        data.weekly_off_policy_records["E001"] = [pol_zero]
        data.weekly_off_policies["E002"] = pol_dfl
        data.weekly_off_policy_records["E002"] = []
        for d in dates:
            data.daily_weekly_off_policy[("E001", d)] = pol_zero
            data.daily_weekly_off_policy[("E002", d)] = pol_dfl

        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B002", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0)
        _add_open_rule_and_coverage(data, "B002", "P001", 1, 1, 3.0)

        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        self.assertTrue(res.solver_feasible)
        sched = {(s.employee_id, s.work_date): s.status for s in res.day_schedules}
        # E001 with max=0 must get 0 WEEKLY_OFF days; E002 on 3-day partial week isn't forced to take an off!
        self.assertEqual(sum(1 for d in dates if sched[("E001", d)] == "WEEKLY_OFF"), 0)
        self.assertEqual(sum(1 for d in dates if sched[("E002", d)] == "WEEKLY_OFF"), 0)

    def test_04_unqualified_exclusion_shift_rest_multi_brand_and_diagnostic(self) -> None:
        """Enforce qualification gating, Day 0 rest, multi-brand packing, and non-publishable DIAGNOSTIC."""
        dates = [date(2026, 12, 1), date(2026, 12, 2)]
        data = _make_minimal_data(dates, num_emps=2)
        # E001 is NOT qualified for P002 (only P001), even though assigned to B002/P002; E002 IS qualified -> advisory!
        data.employee_qualifications["E001"] = {"P001"}
        data.daily_eligibility.clear()
        data.assignments.clear()
        data.unqualified_assignments.clear()
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E001", "B002", "P002")  # lacks P002 qualification!
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0)
        _add_open_rule_and_coverage(data, "B002", "P002", 1, 1, 1.0)

        res_inf = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        self.assertEqual(res_inf.status, "INFEASIBLE")
        self.assertFalse(res_inf.is_publishable)
        self.assertEqual(res_inf.solve_calls, 1)
        b2_conflicts = [c for c in res_inf.deterministic_conflicts if c.brand_id == "B002"]
        self.assertTrue(b2_conflicts)
        advisory = b2_conflicts[0].details.get("advisory_unassigned_qualified_peers", [])
        self.assertTrue(any(p["employee_id"] == "E002" and p["requires_assignment_or_override"] for p in advisory))

        # Verify DIAGNOSTIC reports shortage and is always non-publishable
        res_diag = solve_v2_roster(data, V2SolverConfig(mode="DIAGNOSTIC"))
        self.assertTrue(res_diag.solver_feasible)
        self.assertFalse(res_diag.is_publishable)
        self.assertEqual(len(res_diag.coverage_shortages), 2)

        # Grant qualification to E001 for P002 AND set Day 0 EVENING shift -> Dec 1 cannot pick MORNING (10h < 11h)
        data.employee_qualifications["E001"] = {"P001", "P002"}
        data.assignments.clear()
        data.unqualified_assignments.clear()
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E001", "B002", "P002")
        data.day_0_shifts["E001"] = HistoricalShiftData("E001", date(2026, 11, 30), "SH003", time(22, 0), "WORK")

        res_mb = solve_v2_roster(data, V2SolverConfig(mode="STRICT", allow_multi_brand_per_shift=True))
        self.assertTrue(res_mb.solver_feasible)
        dec1_sched = next(s for s in res_mb.day_schedules if s.employee_id == "E001" and s.work_date == date(2026, 12, 1))
        self.assertNotEqual(dec1_sched.shift_id, "SH002")
        dec1_brands = {a.brand_id for a in res_mb.assignments if a.employee_id == "E001" and a.work_date == date(2026, 12, 1)}
        self.assertEqual(dec1_brands, {"B001", "B002"})

        # Even 0-shortage DIAGNOSTIC stays non-publishable
        res_diag_ok = solve_v2_roster(data, V2SolverConfig(mode="DIAGNOSTIC"))
        self.assertEqual(len(res_diag_ok.coverage_shortages), 0)
        self.assertFalse(res_diag_ok.is_publishable)

    def test_05_fixed_holiday_replacement_off_no_auto_compoff(self) -> None:
        """Public holiday on FIXED weekly off marks HOLIDAY and creates PENDING_MANAGER_SELECTION obligation."""
        dates = [date(2026, 12, d) for d in range(21, 28)]  # Mon Dec 21 .. Sun Dec 27
        data = _make_minimal_data(dates, num_emps=1)
        data.public_holidays[date(2026, 12, 25)] = PublicHolidayData("H022", "Christmas", date(2026, 12, 25), "IN-MH")
        pol_fri = WeeklyOffPolicyData("WOP1", "E001", 1, 1, "FIXED", [4], dates[0], dates[-1], True, "EXPLICIT_POLICY")
        data.weekly_off_policies["E001"] = pol_fri
        data.weekly_off_policy_records["E001"] = [pol_fri]
        for d in dates:
            data.daily_weekly_off_policy[("E001", d)] = pol_fri
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_open_rule_and_coverage(
            data, "B001", "P001", 1, 1, 3.0,
            weekdays={0: True, 1: True, 2: True, 3: True, 4: False, 5: True, 6: True},
            holiday_policy="CLOSED",
        )
        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        self.assertTrue(res.solver_feasible)
        self.assertEqual(len(res.replacement_off_requirements), 1)
        ob = res.replacement_off_requirements[0]
        self.assertEqual(ob.status, "PENDING_MANAGER_SELECTION")
        self.assertFalse(ob.auto_approved_comp_off)
        dec25 = next(s for s in res.day_schedules if s.work_date == date(2026, 12, 25))
        self.assertEqual(dec25.status, "HOLIDAY")

    def test_06_live_v2_dev_september_and_december_2026_strict_and_lr003_infeasible(self) -> None:
        """Read-only integration check against datastraw_roster_v2_dev for Sep & Dec 2026."""
        db_url = os.environ.get(
            "DATASTRAW_V2_TEST_DB_URL",
            "postgresql+psycopg2://postgres:saif2729@localhost:5432/datastraw_roster_v2_dev",
        )
        engine = create_engine(db_url)
        try:
            with Session(engine) as db:
                self.assertEqual(db.execute(text("SELECT current_database()")).scalar_one(), "datastraw_roster_v2_dev")
                for yr, mo, exp_hol_emp, exp_hol_date in [
                    (2026, 9, "E025", date(2026, 9, 14)),
                    (2026, 12, "E028", date(2026, 12, 25)),
                ]:
                    data = load_v2_scheduling_data(db, yr, mo, "IN-MH")
                    res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
                    self.assertEqual(res.solve_calls, 1)
                    self.assertTrue(res.solver_feasible)
                    self.assertEqual(res.status, "OPTIMAL")
                    self.assertEqual(len(res.coverage_shortages), 0)
                    self.assertEqual(len(res.replacement_off_requirements), 1)
                    self.assertEqual(res.replacement_off_requirements[0].employee_id, exp_hol_emp)
                    self.assertEqual(res.replacement_off_requirements[0].holiday_date, exp_hol_date)
                    self.assertFalse(res.replacement_off_requirements[0].auto_approved_comp_off)
                    self.assertEqual(len(res.preference_outcomes), 10)
                    by_pid = {p.preference_id: p for p in res.preference_outcomes}
                    # E030 has max_offs_per_week=2, so both preferred weekdays satisfy completely
                    self.assertTrue(by_pid["PRF009"].satisfied)
                    self.assertTrue(by_pid["PRF010"].satisfied)
                    # Every missed preferred target date carries an explicit deterministic reason
                    for pref_out in res.preference_outcomes:
                        for miss_dt in pref_out.missed_dates:
                            self.assertTrue(pref_out.unsatisfied_reasons.get(miss_dt.isoformat()))
                    # In Sep, all primary wt=15 preferred days are satisfied
                    if mo == 9:
                        for pid in ("PRF001", "PRF003", "PRF005", "PRF007", "PRF009"):
                            self.assertTrue(by_pid[pid].satisfied)
                    # In Dec, E024 covers E023's Friday comp-off Dec 18 -> PRF005 misses Dec 18 with COVERAGE_REQUIRED_CONFLICT
                    if mo == 12:
                        self.assertIn(date(2026, 12, 18), by_pid["PRF005"].missed_dates)
                        self.assertIn(
                            "COVERAGE_REQUIRED_CONFLICT",
                            by_pid["PRF005"].unsatisfied_reasons["2026-12-18"],
                        )

                # Simulate approving LR003 in memory on Dec 2026 -> STRICT INFEASIBLE + deterministic B006 explanation
                dec_data = load_v2_scheduling_data(db, 2026, 12, "IN-MH")
                dec_data.absences[("E006", date(2026, 12, 17))] = AbsenceRecord(
                    "E006", date(2026, 12, 17), "LEAVE", "LR003", "leave_requests", "PLANNED"
                )
                inf_res = solve_v2_roster(dec_data, V2SolverConfig(mode="STRICT"))
                self.assertEqual(inf_res.solve_calls, 1)
                self.assertEqual(inf_res.status, "INFEASIBLE")
                self.assertFalse(inf_res.has_solution)
                self.assertFalse(inf_res.is_publishable)
                b6 = [c for c in inf_res.deterministic_conflicts if c.brand_id == "B006" and c.conflict_date == date(2026, 12, 17)]
                self.assertEqual(len(b6), 4)
                self.assertTrue(all("LR003" in c.message for c in b6))
                self.assertEqual(db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), 0)
        finally:
            engine.dispose()
