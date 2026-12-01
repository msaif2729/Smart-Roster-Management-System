"""Focused tests for Sequential Lexicographic CP-SAT Solver Execution (Module 3 Step 5).

Verifies STRICT vs DIAGNOSTIC solver execution, lexicographic stages (Stage 0-4),
assignment & shortage extraction, preference and L1 fairness optimization,
OPTIMAL/FEASIBLE/INFEASIBLE/UNKNOWN/MODEL_INVALID statuses, configurable parameters,
non-publishability of diagnostic runs, and live PostgreSQL December 2026 solving.
"""

from datetime import date, time
import os
import sys
import unittest

from ortools.sat.python import cp_model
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
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    PreferenceData,
    PublicHolidayData,
    ShiftData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    load_scheduling_data,
)
from app.solver.lexicographic_solver import (
    RosterSolveResult,
    SolverExecutionConfig,
    solve_roster_model,
)
from app.solver.model_builder import ModelConfig, build_roster_model
from app.tests.test_pre_solver_validator import build_valid_fixture


def _build_single_emp_fixture(req_hours: float = 3.0):
    """Build a feasible 1-employee December 2026 fixture fitting partial-week caps and offs."""
    data = build_valid_fixture(2026, 12)
    req_mins = int(round(req_hours * 60))
    data.coverage_requirements[("B001", "P001")][0].required_hours_per_employee = req_hours
    data.coverage_requirements[("B001", "P001")][0].required_minutes_per_employee = req_mins
    for d in data.dates:
        if d.weekday() == 6 or d == date(2026, 12, 31):
            data.operating_processes[d] = set()
        else:
            data.daily_coverage[("B001", "P001", d)] = (1, 1, req_hours)
    return data


def _add_employee(
    data,
    emp_id: str,
    policy_type: str = "FLEXIBLE",
    offs_per_week: int = 1,
    fixed_weekdays=None,
):
    """Attach an additional employee with default capacity and weekly-off policy."""
    fixed_days = list(fixed_weekdays or [])
    data.employees[emp_id] = EmployeeData(emp_id, emp_id, f"Emp {emp_id}", f"{emp_id.lower()}@example.com", "POD01", 8.0, 48.0)
    cap = CapacityData(f"CAP_{emp_id}", emp_id, 8.0, 48.0, 11.0, date(2026, 1, 1), None)
    data.capacities[emp_id] = cap
    data.capacity_records[emp_id] = [cap]
    pol = WeeklyOffPolicyData(
        f"WOP_{emp_id}", emp_id, offs_per_week, policy_type, fixed_days, date(2026, 1, 1), None, True
    )
    data.weekly_off_policies[emp_id] = pol
    data.weekly_off_policy_records[emp_id] = [pol]
    data.eligible_brand_processes[emp_id] = set()
    for d in data.dates:
        data.daily_capacity[(emp_id, d)] = cap
        data.daily_weekly_off_policy[(emp_id, d)] = pol
        data.daily_eligibility[(emp_id, d)] = set()


def _assign_employee_bp(
    data,
    asg_id: str,
    emp_id: str,
    brand_id: str,
    process_id: str,
    assignment_type: str = "PRIMARY",
):
    """Grant employee eligibility and role tag across the whole scheduling period."""
    is_backup = assignment_type == "BACKUP"
    is_primary = assignment_type == "PRIMARY"
    data.assignments.append(
        AssignmentData(
            asg_id,
            emp_id,
            brand_id,
            process_id,
            assignment_type,
            is_backup,
            is_primary,
            1 if is_primary else 2,
            date(2026, 1, 1),
            None,
            True,
        )
    )
    data.role_is_backup[(emp_id, brand_id, process_id)] = is_backup
    data.eligible_brand_processes[emp_id].add((brand_id, process_id))
    for d in data.dates:
        data.daily_eligibility[(emp_id, d)].add((brand_id, process_id))


def _add_brand_process(data, brand_id: str, process_id: str, min_staff: int, max_staff: int, req_hours: float):
    """Add a second brand/process open Mon-Sat (excluding Dec 31 for clean partial-week 1-emp feasibility)."""
    if brand_id not in data.brands:
        data.brands[brand_id] = BrandData(brand_id, brand_id, f"Brand {brand_id}", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
    req_mins = int(round(req_hours * 60))
    data.working_rules[(brand_id, process_id)] = [
        WorkingRuleData(
            f"WR_{brand_id}_{process_id}",
            brand_id,
            process_id,
            {0: True, 1: True, 2: True, 3: True, 4: True, 5: True, 6: False},
            "CLOSED",
            date(2026, 1, 1),
            None,
        )
    ]
    data.coverage_requirements[(brand_id, process_id)] = [
        CoverageRequirementData(
            f"COV_{brand_id}_{process_id}",
            brand_id,
            process_id,
            min_staff,
            max_staff,
            req_hours,
            req_mins,
            date(2026, 1, 1),
            None,
        )
    ]
    for d in data.dates:
        data.daily_coverage[(brand_id, process_id, d)] = (min_staff, max_staff, req_hours)
        if d.weekday() != 6 and d != date(2026, 12, 31) and d not in data.public_holidays:
            data.operating_processes[d].add((brand_id, process_id))


class TestLexicographicSolver(unittest.TestCase):
    """Step 5 solver execution and optimization verification tests."""

    def test_01_strict_optimal_extraction_and_model_preservation(self):
        """Solve a STRICT model to OPTIMAL and extract canonical schedules and assignments cleanly."""
        data = _build_single_emp_fixture(req_hours=3.0)
        data.working_rules[("B001", "P001")][0].weekdays[4] = False
        for d in data.dates:
            if d.weekday() == 4:
                data.operating_processes[d] = set()
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            "WOP1", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True
        )
        data.daily_weekly_off_policy = {("E001", d): data.weekly_off_policies["E001"] for d in data.dates}
        data.absences[("E001", date(2026, 12, 11))] = AbsenceRecord(
            "E001", date(2026, 12, 11), "LEAVE", "LR001", "leave_requests"
        )
        data.public_holidays[date(2026, 12, 25)] = PublicHolidayData(
            "H001", "Christmas", date(2026, 12, 25), "IN-MH"
        )

        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        exec_cfg = SolverExecutionConfig(
            max_time_in_seconds=10.0,
            num_workers=4,
            random_seed=42,
            preserve_input_model=True,
        )
        res = solve_roster_model(built, exec_cfg)

        self.assertIsInstance(res, RosterSolveResult)
        self.assertEqual(res.mode, "STRICT")
        self.assertEqual(res.status, "OPTIMAL")
        self.assertTrue(res.has_solution)
        self.assertTrue(res.solver_feasible)
        self.assertTrue(res.solver_optimal)
        self.assertFalse(res.independent_validation_completed)
        self.assertFalse(res.is_publishable)
        self.assertIn("Step 6", res.publishability_reason)
        self.assertTrue(res.statistics.all_required_stages_optimal)
        self.assertEqual(res.statistics.stages_required, 4)
        self.assertEqual(res.statistics.stages_optimal, 4)
        self.assertEqual(res.statistics.non_optimal_stage_indices, [])
        self.assertTrue(all(st.is_proven_optimal and st.optimality_gap_note is None for st in res.stage_results))
        self.assertEqual(len(res.coverage_shortages), 0)
        self.assertGreaterEqual(res.runtime_seconds, 0.0)
        self.assertEqual(len(res.day_schedules), 31)
        self.assertEqual(res.statistics.num_employees, 1)
        self.assertEqual(res.statistics.num_dates, 31)

        by_date = {ds.work_date: ds for ds in res.day_schedules}
        self.assertEqual(by_date[date(2026, 12, 11)].status, "LEAVE")
        self.assertEqual(by_date[date(2026, 12, 11)].absence_source_id, "LR001")
        self.assertEqual(by_date[date(2026, 12, 25)].status, "HOLIDAY")
        self.assertEqual(by_date[date(2026, 12, 4)].status, "WEEKLY_OFF")
        self.assertEqual(by_date[date(2026, 12, 1)].status, "WORK")
        self.assertEqual(by_date[date(2026, 12, 1)].shift_id, "SH001")
        self.assertEqual(by_date[date(2026, 12, 1)].assigned_hours, 3.0)
        self.assertEqual(by_date[date(2026, 12, 1)].shift_net_hours, 8.0)
        self.assertEqual(by_date[date(2026, 12, 1)].buffer_hours, 5.0)

        # Assignments match WORK schedules and no assignments on non-WORK days
        work_dates = {ds.work_date for ds in res.day_schedules if ds.status == "WORK"}
        asg_dates = {a.work_date for a in res.assignments}
        self.assertEqual(asg_dates, work_dates)
        self.assertTrue(all(a.brand_id == "B001" and a.process_id == "P001" and not a.is_backup for a in res.assignments))
        self.assertEqual(res.statistics.total_shifts_assigned, len(work_dates))
        self.assertEqual(res.statistics.total_process_allocations, len(res.assignments))
        self.assertEqual(res.statistics.total_backup_allocations, 0)

        # Pending replacement off obligation forwarded cleanly
        self.assertEqual(len(res.replacement_off_requirements), 1)
        self.assertEqual(res.replacement_off_requirements[0].holiday_date, date(2026, 12, 25))

        # Input CpModel remained unmutated (re-running still succeeds identically)
        self.assertFalse(built.model.Proto().objective.vars)
        res_again = solve_roster_model(built, exec_cfg)
        self.assertEqual(res_again.status, "OPTIMAL")

    def test_02_lexicographic_backup_minimization_and_no_buffer_padding(self):
        """Stage 2 prioritizes PRIMARY over BACKUP and Stage 3 prevents unnecessary extra allocations."""
        data = _build_single_emp_fixture(req_hours=6.0)
        _add_employee(data, "E002", policy_type="FIXED", offs_per_week=1, fixed_weekdays=[6])
        # B002/P001 requires 6h -> 6h + 6h > 8h so E002 cannot cover both B001 and B002 in one shift
        _add_brand_process(data, "B002", "P001", min_staff=1, max_staff=1, req_hours=6.0)
        # B003/P001 is optional (min_staff=0, max_staff=1, 2h) fitting inside E001's 2h leftover buffer
        _add_brand_process(data, "B003", "P001", min_staff=0, max_staff=1, req_hours=2.0)
        _assign_employee_bp(data, "ASG2", "E002", "B002", "P001", assignment_type="PRIMARY")
        _assign_employee_bp(data, "ASG3", "E002", "B001", "P001", assignment_type="BACKUP")
        _assign_employee_bp(data, "ASG4", "E001", "B003", "P001", assignment_type="PRIMARY")

        # Give E001 FIXED Sunday off so E001 covers B001/P001 cleanly every Mon-Sat (except Dec 31 closed)
        data.weekly_off_policies["E001"] = WeeklyOffPolicyData(
            "WOP1", "E001", 1, "FIXED", [6], date(2026, 1, 1), None, True
        )
        data.daily_weekly_off_policy = {
            **data.daily_weekly_off_policy,
            **{("E001", d): data.weekly_off_policies["E001"] for d in data.dates},
        }

        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        res = solve_roster_model(built, SolverExecutionConfig(max_time_in_seconds=10.0, num_workers=4))

        self.assertEqual(res.status, "OPTIMAL")
        self.assertEqual(res.statistics.stage_2_backups_min, 0)
        self.assertEqual(res.statistics.total_backup_allocations, 0)
        # Zero optional B003 padding into E001's 2h buffer; exact minimum allocations for B001 and B002 only
        open_days_b1 = sum(1 for d in data.dates if ("B001", "P001") in data.operating_processes[d])
        open_days_b2 = sum(1 for d in data.dates if ("B002", "P001") in data.operating_processes[d])
        self.assertEqual(res.statistics.stage_3_allocations_min, open_days_b1 + open_days_b2)
        self.assertEqual(res.statistics.total_process_allocations, open_days_b1 + open_days_b2)

    def test_03_stage4_preferences_and_l1_fairness_never_worsen_earlier_stages(self):
        """Stage 4 honors PREFERRED_OFF, PREFERRED_WORK, and PREFERRED_SHIFT within frozen Z1..Z3."""
        data = _build_single_emp_fixture(req_hours=3.0)
        # Close B001/P001 every day except Dec 1-2 with min_staff=1 and two flexible employees -> 1 shift/day needed
        for d in data.dates:
            if d not in (date(2026, 12, 1), date(2026, 12, 2)):
                data.operating_processes[d] = set()
        # Add second shift SH002 (08:00-16:00, 60m break = 7h net)
        s2_start, s2_end = time(8, 0), time(16, 0)
        data.shifts["SH002"] = ShiftData("SH002", "MORNING", "Morning", s2_start, s2_end, 60, 480, 420, 7.0, True)
        for s1_id, s1 in data.shifts.items():
            for s2_id, s2 in data.shifts.items():
                data.rest_matrix[(s1_id, s2_id)] = calculate_rest_hours_between_shifts(s1, s2)

        _add_employee(data, "E002", policy_type="FLEXIBLE", offs_per_week=1)
        _assign_employee_bp(data, "ASG2", "E002", "B001", "P001", assignment_type="PRIMARY")

        # E001 prefers OFF on Dec 1 and shift SH002; E002 prefers WORK on Dec 1 and shift SH002
        data.preferences = [
            PreferenceData("PRF1", "E001", "PREFERRED_OFF", None, date(2026, 12, 1), None, 20),
            PreferenceData("PRF2", "E002", "PREFERRED_WORK", None, date(2026, 12, 1), None, 20),
            PreferenceData("PRF3", "E001", "PREFERRED_SHIFT", None, None, "SH002", 15),
            PreferenceData("PRF4", "E002", "PREFERRED_SHIFT", None, None, "SH002", 15),
        ]

        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        res = solve_roster_model(built, SolverExecutionConfig(max_time_in_seconds=10.0, num_workers=4))

        self.assertEqual(res.status, "OPTIMAL")
        # Minimum total shifts = 2 (1 shift on Dec 1 + 1 shift on Dec 2)
        self.assertEqual(res.statistics.stage_1_shifts_min, 2)
        self.assertEqual(res.statistics.total_shifts_assigned, 2)
        # Fairness + preferences split Dec 1 -> E002 (WORK + SH002), Dec 2 -> E001 (SH002, 1 shift each!)
        asg_by_date = {a.work_date: a for a in res.assignments}
        self.assertEqual(asg_by_date[date(2026, 12, 1)].employee_id, "E002")
        self.assertEqual(asg_by_date[date(2026, 12, 1)].shift_id, "SH002")
        self.assertEqual(asg_by_date[date(2026, 12, 2)].employee_id, "E001")
        self.assertEqual(asg_by_date[date(2026, 12, 2)].shift_id, "SH002")
        self.assertEqual(res.statistics.stage_4_penalty_min, 0)

    def test_04_strict_infeasible_does_not_relax_hard_constraints(self):
        """Understaffed STRICT model returns INFEASIBLE without relaxing coverage or H1-H12."""
        data = _build_single_emp_fixture(req_hours=3.0)
        # Demand 2 staff on Dec 1 when only 1 employee exists -> strictly infeasible
        data.daily_coverage[("B001", "P001", date(2026, 12, 1))] = (2, 2, 3.0)
        built = build_roster_model(data, ModelConfig(mode="STRICT"))

        res = solve_roster_model(built, SolverExecutionConfig(max_time_in_seconds=10.0))

        self.assertEqual(res.status, "INFEASIBLE")
        self.assertFalse(res.has_solution)
        self.assertFalse(res.solver_feasible)
        self.assertFalse(res.solver_optimal)
        self.assertFalse(res.independent_validation_completed)
        self.assertFalse(res.is_publishable)
        self.assertEqual(res.day_schedules, [])
        self.assertEqual(res.assignments, [])
        self.assertEqual(res.coverage_shortages, [])

    def test_05_diagnostic_mode_extracts_shortages_and_is_never_publishable(self):
        """DIAGNOSTIC extracts exact shortages on infeasible demand and is never publishable even with 0 shortages."""
        # Case A: Shortage exists on Dec 1 and Dec 2 (min_staff=2, max 1 available)
        data_short = _build_single_emp_fixture(req_hours=3.0)
        data_short.daily_coverage[("B001", "P001", date(2026, 12, 1))] = (2, 2, 3.0)
        data_short.daily_coverage[("B001", "P001", date(2026, 12, 2))] = (2, 2, 3.0)

        built_diag = build_roster_model(data_short, ModelConfig(mode="DIAGNOSTIC"))
        res_diag = solve_roster_model(built_diag, SolverExecutionConfig(max_time_in_seconds=10.0))

        self.assertIn(res_diag.status, ("OPTIMAL", "FEASIBLE"))
        self.assertTrue(res_diag.has_solution)
        self.assertTrue(res_diag.solver_feasible)
        self.assertFalse(res_diag.is_publishable)
        self.assertIn("DIAGNOSTIC", res_diag.publishability_reason)
        self.assertEqual(res_diag.statistics.stage_0_shortage_min, 2)
        self.assertEqual(res_diag.statistics.total_shortage_headcount, 2)
        self.assertEqual(len(res_diag.coverage_shortages), 2)
        by_short_date = {s.work_date: s for s in res_diag.coverage_shortages}
        self.assertEqual(by_short_date[date(2026, 12, 1)].required_min_staff, 2)
        self.assertEqual(by_short_date[date(2026, 12, 1)].assigned_staff, 1)
        self.assertEqual(by_short_date[date(2026, 12, 1)].shortage_headcount, 1)
        self.assertEqual(by_short_date[date(2026, 12, 2)].shortage_headcount, 1)

        # Case B: Zero-shortage DIAGNOSTIC run MUST still have is_publishable = False
        data_ok = _build_single_emp_fixture(req_hours=3.0)
        built_diag_ok = build_roster_model(data_ok, ModelConfig(mode="DIAGNOSTIC"))
        res_diag_ok = solve_roster_model(built_diag_ok, SolverExecutionConfig(max_time_in_seconds=10.0))

        self.assertEqual(res_diag_ok.status, "OPTIMAL")
        self.assertTrue(res_diag_ok.solver_feasible)
        self.assertTrue(res_diag_ok.solver_optimal)
        self.assertEqual(res_diag_ok.statistics.total_shortage_headcount, 0)
        self.assertFalse(res_diag_ok.is_publishable)

    def test_06_live_december_2026_db_strict_vs_diagnostic(self):
        """Verify live PostgreSQL Dec 2026 data solves cleanly in STRICT and DIAGNOSTIC with zero shortages."""
        engine = create_engine(settings.DATABASE_URL)
        with Session(engine) as session:
            data = load_scheduling_data(session, 2026, 12)
        engine.dispose()

        strict_built = build_roster_model(
            data, ModelConfig(mode="STRICT", max_brands_per_employee_per_day=2)
        )
        strict_res = solve_roster_model(
            strict_built,
            SolverExecutionConfig(
                max_time_in_seconds=25.0,
                stage_time_limits={1: 10.0, 2: 10.0, 3: 3.0, 4: 2.0},
                num_workers=8,
            ),
        )
        self.assertIn(strict_res.status, ("OPTIMAL", "FEASIBLE"))
        self.assertTrue(strict_res.has_solution)
        self.assertTrue(strict_res.solver_feasible)
        self.assertFalse(strict_res.is_publishable)  # Not validated by Step 6 yet
        self.assertEqual(len(strict_res.day_schedules), 30 * 31)
        self.assertEqual(len(strict_res.coverage_shortages), 0)

        diag_built = build_roster_model(data, ModelConfig(mode="DIAGNOSTIC"))
        diag_res = solve_roster_model(
            diag_built,
            SolverExecutionConfig(
                max_time_in_seconds=16.0,
                stage_time_limits={0: 8.0, 1: 2.0, 2: 2.0, 3: 2.0, 4: 2.0},
                num_workers=8,
            ),
        )
        self.assertIn(diag_res.status, ("OPTIMAL", "FEASIBLE"))
        self.assertTrue(diag_res.has_solution)
        self.assertTrue(diag_res.solver_feasible)
        self.assertFalse(diag_res.independent_validation_completed)
        self.assertFalse(diag_res.is_publishable)
        self.assertEqual(diag_res.solver_optimal, diag_res.statistics.all_required_stages_optimal)
        self.assertEqual(diag_res.status, "OPTIMAL" if diag_res.solver_optimal else "FEASIBLE")
        for st in diag_res.stage_results:
            self.assertEqual(st.is_proven_optimal, st.status == "OPTIMAL")
            if st.status != "OPTIMAL":
                self.assertIsNotNone(st.optimality_gap_note)
        self.assertEqual(len(diag_res.day_schedules), 30 * 31)
        self.assertEqual(len(diag_res.coverage_shortages), 0)

    def test_07_timeout_unknown_and_stage_budget_fallback(self):
        """Tight timeouts return UNKNOWN when uninitialized, or preserve best prior solution cleanly."""
        # Use live Dec 2026 DIAGNOSTIC model with 0.001s budget so Stage 0 cannot finish before deadline
        engine = create_engine(settings.DATABASE_URL)
        with Session(engine) as session:
            data = load_scheduling_data(session, 2026, 12)
        engine.dispose()

        diag_built = build_roster_model(data, ModelConfig(mode="DIAGNOSTIC"))
        timeout_res = solve_roster_model(
            diag_built,
            SolverExecutionConfig(max_time_in_seconds=0.001, num_workers=1),
        )
        self.assertEqual(timeout_res.status, "UNKNOWN")
        self.assertFalse(timeout_res.has_solution)
        self.assertFalse(timeout_res.is_publishable)
        self.assertEqual(timeout_res.day_schedules, [])
        self.assertEqual(timeout_res.assignments, [])

        # Non-lexicographic mode executes Stage 1 only for STRICT and validates parameters strictly
        simple_built = build_roster_model(_build_single_emp_fixture(), ModelConfig(mode="STRICT"))
        single_stage_res = solve_roster_model(
            simple_built,
            SolverExecutionConfig(
                enable_lexicographic_optimization=False,
                extra_sat_parameters={"cp_model_presolve": True},
            ),
        )
        self.assertEqual(single_stage_res.status, "OPTIMAL")
        self.assertEqual(len(single_stage_res.stage_results), 1)
        self.assertEqual(single_stage_res.stage_results[0].stage_index, 1)

    def test_08_model_invalid_and_config_validation(self):
        """Corrupted CpModel returns MODEL_INVALID cleanly; invalid SolverExecutionConfig raises ValueError."""
        built = build_roster_model(_build_single_emp_fixture(), ModelConfig(mode="STRICT"))
        # Inject an invalid domain variable directly into CpModel (lb > ub)
        built.model.NewIntVar(5, 1, "corrupted_domain_var")

        res = solve_roster_model(built)
        self.assertEqual(res.status, "MODEL_INVALID")
        self.assertFalse(res.has_solution)
        self.assertFalse(res.solver_feasible)
        self.assertFalse(res.solver_optimal)
        self.assertFalse(res.is_publishable)
        self.assertTrue(len(res.model_validation_message) > 0)
        self.assertEqual(res.day_schedules, [])

        with self.assertRaises(ValueError):
            solve_roster_model(built, SolverExecutionConfig(max_time_in_seconds=0.0))
        with self.assertRaises(ValueError):
            solve_roster_model(built, SolverExecutionConfig(extra_sat_parameters={"nonexistent_param_xyz": 1}))

    def test_09_partial_stage_feasibility_and_timeout_status_preservation(self):
        """If Stage 0/1 finds a feasible solution and a later stage hits FEASIBLE/UNKNOWN timeout, preserve solution without claiming OPTIMAL."""
        engine = create_engine(settings.DATABASE_URL)
        with Session(engine) as session:
            data = load_scheduling_data(session, 2026, 12)
        engine.dispose()

        diag_built = build_roster_model(data, ModelConfig(mode="DIAGNOSTIC"))
        # Stage 0 gets 3.0s (finds FEASIBLE shortages), Stage 1 gets 0.0001s (hits UNKNOWN) -> preserves Stage 0 snapshot cleanly
        res = solve_roster_model(
            diag_built,
            SolverExecutionConfig(
                max_time_in_seconds=5.0,
                stage_time_limits={0: 3.0, 1: 0.0001, 2: 0.0001, 3: 0.0001, 4: 0.0001},
                num_workers=4,
            ),
        )

        self.assertTrue(res.has_solution)
        self.assertTrue(res.solver_feasible)
        self.assertFalse(res.solver_optimal)
        self.assertEqual(res.status, "FEASIBLE")
        self.assertFalse(res.is_publishable)
        self.assertFalse(res.independent_validation_completed)
        self.assertFalse(res.statistics.all_required_stages_optimal)
        self.assertGreaterEqual(len(res.statistics.non_optimal_stage_indices), 1)
        self.assertTrue(any(not st.is_proven_optimal for st in res.stage_results))
        self.assertTrue(any(st.optimality_gap_note is not None for st in res.stage_results))
        self.assertEqual(len(res.day_schedules), 30 * 31)
        self.assertEqual(len(res.coverage_shortages), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

