"""Phase 2 Regression Tests: Automatic H7/H6 Prior-Month Boundary Context Handling.

Covers:
1. Cold-start generation without published history (zero fabrication).
2. Nov 2026 (PUBLISHED) -> Dec 2026 automatic boundary hydration & solver/validator parity.
3. Dec 2026 (PUBLISHED) -> Jan 2027 4-day cross-year boundary (carry-forward + H6 work mins).
4. Explicit caller prior_month_context preserved without DB overwrite.
5. Region isolation, non-PUBLISHED run exclusion, and new-employee cold-start guard.
6. Override/Approval reconstruction parity via persisted notes['prior_month_context'].
"""

from datetime import date, datetime, timezone
import os
import sys
import unittest
from unittest.mock import patch

from sqlalchemy import select, text

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.db.session import SessionLocal
from app.models.master import Brand, Employee, Process
from app.models.roster import RosterDaySchedule, RosterRun
from app.models.scheduling import EmployeeCapacity, Shift, WeeklyOffPolicy
from app.schemas.roster_schemas import PriorMonthEmployeeContextInput, RosterGenerationRequest
from app.solver.boundary_context import (
    deserialize_prior_month_context_from_notes,
    load_published_prior_month_context,
)
from app.solver.data_loader import (
    AssignmentData,
    BrandData,
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    PodData,
    ProcessData,
    SchedulingInputData,
    ShiftData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    calculate_shift_durations,
)
from app.solver.independent_validator import validate_roster_solution
from app.solver.model_builder import ModelConfig, PriorMonthEmployeeContext
from app.solver.orchestrator import generate_roster_workflow
from app.solver.override_service import _reconstruct_prior_context_and_replacements
from app.solver.run_reader import _safe_parse_notes

import calendar


def _build_real_entity_single_emp_fixture(
    db,
    year: int,
    month: int,
    *,
    emp_id: str,
    brand_id: str,
    process_id: str,
    shift_row: Shift,
    close_sundays: bool = True,
) -> SchedulingInputData:
    """Build an in-memory SchedulingInputData using real PostgreSQL PKs (for DB persistence tests)."""
    _, last_day = calendar.monthrange(year, month)
    start_date = date(year, month, 1)
    end_date = date(year, month, last_day)
    dates = [date(year, month, d) for d in range(1, last_day + 1)]

    emp_row = db.get(Employee, emp_id)
    brand_row = db.get(Brand, brand_id)
    proc_row = db.get(Process, process_id)

    g_m, n_m, n_h = calculate_shift_durations(shift_row.start_time, shift_row.end_time, shift_row.break_minutes)
    sh = ShiftData(
        shift_id=shift_row.shift_id,
        shift_code=shift_row.shift_code,
        shift_name=shift_row.shift_name,
        start_time=shift_row.start_time,
        end_time=shift_row.end_time,
        break_minutes=shift_row.break_minutes,
        gross_duration_minutes=g_m,
        net_work_minutes=n_m,
        net_work_hours=n_h,
        is_active=True,
    )

    data = SchedulingInputData(year=year, month=month, start_date=start_date, end_date=end_date, dates=dates)
    data.shifts[sh.shift_id] = sh
    data.rest_matrix[(sh.shift_id, sh.shift_id)] = calculate_rest_hours_between_shifts(sh, sh)
    pod_key = emp_row.pod_id or "POD_T"
    data.pods[pod_key] = PodData(pod_key, "POD", "Pod", emp_id)
    data.employees[emp_id] = EmployeeData(
        emp_id, emp_row.employee_code, emp_row.full_name, emp_row.email, pod_key, 8.0, 48.0
    )
    data.brands[brand_id] = BrandData(brand_id, brand_row.brand_code, brand_row.brand_name, "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
    data.processes[process_id] = ProcessData(process_id, proc_row.process_code, proc_row.process_name, 3.0, True)

    cap = CapacityData("CAP_1", emp_id, 8.0, 48.0, 11.0, date(2026, 1, 1), None, False)
    data.capacities[emp_id] = cap
    data.capacity_records[emp_id] = [cap]
    data.daily_capacity = {(emp_id, d): cap for d in dates}

    pol = WeeklyOffPolicyData("WOP_1", emp_id, 1, "FLEXIBLE", [], date(2026, 1, 1), None, True)
    data.weekly_off_policies[emp_id] = pol
    data.weekly_off_policy_records[emp_id] = [pol]
    data.daily_weekly_off_policy = {(emp_id, d): pol for d in dates}

    data.assignments.append(
        AssignmentData("ASG_1", emp_id, brand_id, process_id, "PRIMARY", False, True, 1, date(2026, 1, 1), None, True)
    )
    data.eligible_brand_processes[emp_id] = {(brand_id, process_id)}
    data.daily_eligibility = {(emp_id, d): {(brand_id, process_id)} for d in dates}
    data.daily_assignment_type = {(emp_id, d, brand_id, process_id): "PRIMARY" for d in dates}

    weekdays_cfg = {i: (False if (close_sundays and i == 6) else True) for i in range(7)}
    data.working_rules[(brand_id, process_id)] = [
        WorkingRuleData("WR_1", brand_id, process_id, weekdays_cfg, "WORK", date(2026, 1, 1), None)
    ]
    data.coverage_requirements[(brand_id, process_id)] = [
        CoverageRequirementData("COV_1", brand_id, process_id, 1, 1, 3.0, 180, date(2026, 1, 1), None)
    ]
    for d in dates:
        if close_sundays and d.weekday() == 6:
            data.operating_processes[d] = set()
        else:
            data.operating_processes[d] = {(brand_id, process_id)}
            data.daily_coverage[(brand_id, process_id, d)] = (1, 1, 3.0)

    return data


class TestBoundaryContextHandling(unittest.TestCase):
    """Phase 2 tests for automatic published prior-month H7/H6 context loading."""

    @classmethod
    def setUpClass(cls):
        cls.db = SessionLocal()
        emp = cls.db.scalars(select(Employee).filter(Employee.employment_status == "ACTIVE").order_by(Employee.employee_code)).first()
        emp2 = cls.db.scalars(select(Employee).filter(Employee.employment_status == "ACTIVE").order_by(Employee.employee_code).offset(1)).first()
        brand = cls.db.scalars(select(Brand).filter(Brand.active == True).order_by(Brand.brand_code)).first()
        proc = cls.db.scalars(select(Process).filter(Process.active == True).order_by(Process.process_code)).first()
        shift_gen = cls.db.scalars(select(Shift).filter(Shift.shift_code == "GENERAL", Shift.is_active == True)).first()
        if not shift_gen:
            shift_gen = cls.db.scalars(select(Shift).filter(Shift.is_active == True)).first()

        cls.emp_id = emp.employee_id
        cls.emp2_id = emp2.employee_id
        cls.brand_id = brand.brand_id
        cls.proc_id = proc.process_id
        cls.shift_gen = shift_gen

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self._created_run_ids = []

    def tearDown(self):
        if self._created_run_ids:
            self.db.execute(
                text(
                    "DELETE FROM roster_replacement_off_obligations "
                    "WHERE origin_roster_run_id = ANY(:ids) OR roster_run_id = ANY(:ids)"
                ),
                {"ids": self._created_run_ids},
            )
            self.db.execute(
                text("DELETE FROM roster_runs WHERE roster_run_id = ANY(:ids)"),
                {"ids": self._created_run_ids},
            )
            self.db.commit()
            self._created_run_ids.clear()

    def _publish_run_row(self, run_id: int) -> None:
        row = self.db.get(RosterRun, run_id)
        row.status = "PUBLISHED"
        row.published_at = datetime.now(timezone.utc)
        self.db.commit()

    def test_01_cold_start_returns_none_and_zero_fabrication(self):
        """Cold-start month without PUBLISHED Month M-1 returns None and starts carry_forward at 0."""
        ctx = load_published_prior_month_context(
            self.db,
            year=2026,
            month=11,
            region_code="IN-MH",
            active_employee_ids={self.emp_id},
            explicit_prior_context=None,
        )
        self.assertIsNone(ctx)

        nov_cold_data = _build_real_entity_single_emp_fixture(
            self.db, 2026, 11,
            emp_id=self.emp_id, brand_id=self.brand_id, process_id=self.proc_id, shift_row=self.shift_gen,
        )
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=nov_cold_data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={self.emp_id: {self.proc_id}},
        ):
            res_cold = generate_roster_workflow(
                self.db,
                RosterGenerationRequest(year=2026, month=11, mode="STRICT", max_time_in_seconds=10.0),
            )
        self._created_run_ids.append(res_cold.roster_run_id)
        self.assertTrue(res_cold.is_valid)
        ledger = res_cold.weekly_off_ledgers[self.emp_id]
        # Cold-start Nov 2026 (6 ISO weeks): prior_CF=0, W1 (Nov 1)=0, W2..W5=1, W6 (Nov 30)=0 -> total=4, ending_CF=2
        self.assertEqual(ledger.prior_carry_forward_sevenths, 0)
        self.assertEqual(ledger.actual_offs_already_taken, 0)
        self.assertEqual([w.required_offs_in_month for w in ledger.weekly_breakdown], [0, 1, 1, 1, 1, 0])
        self.assertEqual(ledger.ending_fractional_balance_sevenths, 2)

    def test_02_nov_to_dec_2026_and_dec_to_jan_2027_auto_boundary_continuity(self):
        """Published Nov 2026 -> Dec 2026 -> Jan 2027 chain auto-hydrates H7 and H6 boundary context accurately."""
        # 1. Generate & publish Nov 2026 (Mon Nov 30 is WORK 480m since Sun closed; CF = 30 - 28 = 2/7)
        nov_data = _build_real_entity_single_emp_fixture(
            self.db, 2026, 11,
            emp_id=self.emp_id, brand_id=self.brand_id, process_id=self.proc_id, shift_row=self.shift_gen
        )
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=nov_data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={self.emp_id: {self.proc_id}},
        ):
            nov_res = generate_roster_workflow(
                self.db,
                RosterGenerationRequest(year=2026, month=11, mode="STRICT", max_time_in_seconds=10.0),
            )
        self._created_run_ids.append(nov_res.roster_run_id)
        self.assertTrue(nov_res.is_valid)
        self.assertTrue(nov_res.is_publishable)
        self.assertEqual(nov_res.weekly_off_ledgers[self.emp_id].post_replacement_fractional_balance_sevenths, 2)
        self._publish_run_row(nov_res.roster_run_id)

        # Verify loaded prior context directly for Dec 2026
        auto_dec_ctx = load_published_prior_month_context(
            self.db,
            year=2026,
            month=12,
            region_code="IN-MH",
            active_employee_ids={self.emp_id},
            explicit_prior_context=None,
        )
        self.assertIsNotNone(auto_dec_ctx)
        c_dec = auto_dec_ctx[self.emp_id]
        self.assertTrue(c_dec.has_published_history)
        self.assertEqual(c_dec.carry_forward_sevenths, 2)
        self.assertEqual(c_dec.boundary_week_prior_days, 1)
        self.assertEqual(c_dec.boundary_week_prior_accrual_sevenths, 1)
        self.assertEqual(c_dec.boundary_week_actual_offs, 0)
        self.assertEqual(c_dec.boundary_week_actual_work_minutes, 480)
        self.assertEqual(c_dec.boundary_week_prior_weekly_cap_minutes, 2880)

        # 2. Generate Dec 2026 WITHOUT explicit prior_month_context
        dec_data = _build_real_entity_single_emp_fixture(
            self.db, 2026, 12,
            emp_id=self.emp_id, brand_id=self.brand_id, process_id=self.proc_id, shift_row=self.shift_gen,
        )
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=dec_data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={self.emp_id: {self.proc_id}},
        ):
            dec_res = generate_roster_workflow(
                self.db,
                RosterGenerationRequest(year=2026, month=12, mode="STRICT", max_time_in_seconds=10.0),
            )
        self._created_run_ids.append(dec_res.roster_run_id)
        self.assertTrue(dec_res.is_valid)
        self.assertTrue(dec_res.is_publishable)
        dec_ledger = dec_res.weekly_off_ledgers[self.emp_id]
        # With Nov prior_cf_7=2: W1 (Dec 1-6) takes Sun off (req=1); W5 (Dec 28-31) req=0! CF = 2+31-28 = 5!
        self.assertEqual(dec_ledger.prior_carry_forward_sevenths, 2)
        self.assertEqual([w.required_offs_in_month for w in dec_ledger.weekly_breakdown], [1, 1, 1, 1, 0])
        self.assertEqual(dec_ledger.post_replacement_fractional_balance_sevenths, 5)
        self.assertEqual(dec_ledger.ending_fractional_balance_sevenths, 5)

        # Verify override/approval notes reconstruction preserves full boundary context
        dec_run_row = self.db.get(RosterRun, dec_res.roster_run_id)
        dec_notes, _ = _safe_parse_notes(dec_run_row.notes)
        reconstructed_ctx, _ = _reconstruct_prior_context_and_replacements(
            db=self.db,
            roster_run_id=dec_res.roster_run_id,
            run_start_date=date(2026, 12, 1),
            notes=dec_notes,
        )
        self.assertEqual(reconstructed_ctx[self.emp_id].carry_forward_sevenths, 2)
        self.assertEqual(reconstructed_ctx[self.emp_id].boundary_week_prior_days, 1)
        self.assertEqual(reconstructed_ctx[self.emp_id].boundary_week_actual_work_minutes, 480)
        self.assertTrue(reconstructed_ctx[self.emp_id].has_published_history)

        # 3. Publish Dec 2026 and generate Jan 2027 WITHOUT explicit prior_month_context
        self._publish_run_row(dec_res.roster_run_id)
        auto_jan_ctx = load_published_prior_month_context(
            self.db,
            year=2027,
            month=1,
            region_code="IN-MH",
            active_employee_ids={self.emp_id},
            explicit_prior_context=None,
        )
        self.assertIsNotNone(auto_jan_ctx)
        c_jan = auto_jan_ctx[self.emp_id]
        self.assertTrue(c_jan.has_published_history)
        self.assertEqual(c_jan.carry_forward_sevenths, 5)
        self.assertEqual(c_jan.boundary_week_prior_days, 4)  # Dec 28, 29, 30, 31
        self.assertEqual(c_jan.boundary_week_prior_accrual_sevenths, 4)
        self.assertEqual(c_jan.boundary_week_actual_offs, 0)
        self.assertEqual(c_jan.boundary_week_actual_work_minutes, 4 * 480)  # 1920m (32h)
        self.assertEqual(c_jan.boundary_week_prior_weekly_cap_minutes, 2880)

        jan_data = _build_real_entity_single_emp_fixture(
            self.db, 2027, 1,
            emp_id=self.emp_id, brand_id=self.brand_id, process_id=self.proc_id, shift_row=self.shift_gen
        )
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=jan_data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={self.emp_id: {self.proc_id}},
        ):
            jan_res = generate_roster_workflow(
                self.db,
                RosterGenerationRequest(year=2027, month=1, mode="STRICT", max_time_in_seconds=10.0),
            )
        self._created_run_ids.append(jan_res.roster_run_id)
        self.assertTrue(jan_res.is_valid)
        self.assertTrue(jan_res.is_publishable)
        jan_ledger = jan_res.weekly_off_ledgers[self.emp_id]
        # 5 + 31 = 36 -> 5 offs (W1 Jan 1-3 takes Sun off: 5+3=8 -> 1; W2..W5 take 1 each; ending CF = 1)
        self.assertEqual(jan_ledger.prior_carry_forward_sevenths, 5)
        self.assertEqual([w.required_offs_in_month for w in jan_ledger.weekly_breakdown], [1, 1, 1, 1, 1])
        self.assertEqual(jan_ledger.ending_fractional_balance_sevenths, 1)

    def test_03_explicit_context_preserved_over_published_history_and_new_hire_guard(self):
        """Explicit prior_month_context overrides DB auto-loading; unscheduled new employees start cold."""
        nov_data = _build_real_entity_single_emp_fixture(
            self.db, 2026, 11,
            emp_id=self.emp_id, brand_id=self.brand_id, process_id=self.proc_id, shift_row=self.shift_gen
        )
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=nov_data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={self.emp_id: {self.proc_id}},
        ):
            nov_res = generate_roster_workflow(
                self.db,
                RosterGenerationRequest(year=2026, month=11, mode="STRICT", max_time_in_seconds=10.0),
            )
        self._created_run_ids.append(nov_res.roster_run_id)
        self._publish_run_row(nov_res.roster_run_id)

        # 1. Newly hired EMP-002 (not in Nov run) must NOT receive fabricated boundary history
        ctx_with_new = load_published_prior_month_context(
            self.db,
            year=2026,
            month=12,
            region_code="IN-MH",
            active_employee_ids={self.emp_id, self.emp2_id},
            explicit_prior_context=None,
        )
        self.assertIn(self.emp_id, ctx_with_new)
        self.assertNotIn(self.emp2_id, ctx_with_new)

        # 2. Region mismatch (IN-KA) must ignore IN-MH published run
        ctx_wrong_region = load_published_prior_month_context(
            self.db,
            year=2026,
            month=12,
            region_code="IN-KA",
            active_employee_ids={self.emp_id},
            explicit_prior_context=None,
        )
        self.assertIsNone(ctx_wrong_region)

        # 3. Caller-supplied explicit context is preserved verbatim during generate_roster_workflow
        dec_data = _build_real_entity_single_emp_fixture(
            self.db, 2026, 12,
            emp_id=self.emp_id, brand_id=self.brand_id, process_id=self.proc_id, shift_row=self.shift_gen,
        )
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=dec_data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={self.emp_id: {self.proc_id}},
        ):
            explicit_res = generate_roster_workflow(
                self.db,
                RosterGenerationRequest(
                    year=2026,
                    month=12,
                    mode="STRICT",
                    max_time_in_seconds=10.0,
                    prior_month_context={
                        self.emp_id: PriorMonthEmployeeContextInput(
                            employee_id=self.emp_id,
                            carry_forward_sevenths=1,
                            boundary_week_prior_days=1,
                            boundary_week_prior_accrual_sevenths=1,
                            boundary_week_actual_offs=0,
                            boundary_week_actual_work_minutes=0,
                            boundary_week_prior_weekly_cap_minutes=2880,
                            has_published_history=True,
                        )
                    },
                ),
            )
        self._created_run_ids.append(explicit_res.roster_run_id)
        self.assertTrue(explicit_res.is_valid)
        # Explicit CF=1 overrides Nov DB CF=2 -> W1 (1+6=7 -> 1 off), ending_CF = 1+31-28 = 4 (!= DB 5)
        self.assertEqual(explicit_res.weekly_off_ledgers[self.emp_id].prior_carry_forward_sevenths, 1)
        self.assertEqual(
            [w.required_offs_in_month for w in explicit_res.weekly_off_ledgers[self.emp_id].weekly_breakdown],
            [1, 1, 1, 1, 0],
        )
        self.assertEqual(explicit_res.weekly_off_ledgers[self.emp_id].ending_fractional_balance_sevenths, 4)
        exp_notes, _ = _safe_parse_notes(self.db.get(RosterRun, explicit_res.roster_run_id).notes)
        self.assertEqual(exp_notes["prior_month_context"][self.emp_id]["boundary_week_actual_work_minutes"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
