"""Focused tests for Conflict & Result Mapping Layer (Module 3 Step 7).

Verifies full enriched mapping of day schedules, brand/process assignments, shift/workload
summaries, coverage evaluation, replacement-off obligations, preference outcomes, multi-stage
conflict deduplication, four-category classification, publishability gates, and live
PostgreSQL December 2026 STRICT + DIAGNOSTIC end-to-end mapping.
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
    DataLoaderWarning,
    PreferenceData,
    PublicHolidayData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    load_scheduling_data,
)
from app.solver.independent_validator import validate_roster_solution
from app.solver.lexicographic_solver import SolverExecutionConfig, solve_roster_model
from app.solver.model_builder import (
    ModelConfig,
    PriorMonthEmployeeContext,
    build_roster_model,
)
from app.solver.pre_solver_validator import validate_scheduling_data
from app.solver.result_mapper import (
    MAX_CONFLICT_CODE_LENGTH,
    MappedRosterResult,
    map_roster_result,
)
from app.tests.test_pre_solver_validator import build_valid_fixture


def _build_strict_feasible_fixture(req_hours: float = 3.0):
    """Build a self-consistent Dec 2026 fixture with FIXED Friday, Dec 11 leave, and Dec 25 holiday."""
    data = build_valid_fixture(2026, 12)
    req_mins = int(round(req_hours * 60))
    data.coverage_requirements[("B001", "P001")][0].required_hours_per_employee = req_hours
    data.coverage_requirements[("B001", "P001")][0].required_minutes_per_employee = req_mins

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


class TestResultMapper(unittest.TestCase):
    """Step 7 conflict and result mapping tests."""

    def test_01_valid_strict_mapping_schedules_workloads_coverage_and_preferences(self):
        """Map a valid STRICT roster cleanly into enriched schedules, assignments, coverage, workloads, and preferences."""
        data = _build_strict_feasible_fixture(req_hours=3.0)
        # Mandatory Dec 1 shift violates E001 PREFERRED_OFF on Dec 1 (soft preference -> INFO only)
        data.preferences = [
            PreferenceData("PRF1", "E001", "PREFERRED_OFF", None, date(2026, 12, 1), None, 25),
            PreferenceData("PRF2", "E001", "PREFERRED_SHIFT", None, None, "SH001", 15),
        ]

        cfg = ModelConfig(mode="STRICT")
        pre_res = validate_scheduling_data(data)
        solve_res = solve_roster_model(
            build_roster_model(data, cfg), SolverExecutionConfig(max_time_in_seconds=10.0)
        )
        val_res = validate_roster_solution(
            data, solve_res, cfg, employee_qualifications={"E001": {"P001"}}
        )

        mapped = map_roster_result(data, solve_res, val_res, pre_solver_result=pre_res)
        self.assertIsInstance(mapped, MappedRosterResult)
        self.assertEqual(mapped.mode, "STRICT")
        self.assertEqual(mapped.solver_status, "OPTIMAL")
        self.assertTrue(mapped.solver_feasible)
        self.assertTrue(mapped.solver_optimal)
        self.assertEqual(mapped.validation_status, "PASSED")
        self.assertTrue(mapped.independent_validation_completed)
        self.assertTrue(mapped.is_valid)
        self.assertTrue(mapped.is_publishable)
        self.assertEqual(mapped.recommended_run_status, "OPTIMAL")
        self.assertEqual(len(mapped.stage_results), 4)

        # Day schedules & enriched metadata
        self.assertEqual(len(mapped.day_schedules), 31)
        dec1_sched = next(ds for ds in mapped.day_schedules if ds.work_date == date(2026, 12, 1))
        self.assertEqual(dec1_sched.employee_code, "EMP001")
        self.assertEqual(dec1_sched.shift_id, "SH001")
        self.assertEqual(dec1_sched.shift_code, "GEN")
        self.assertEqual(dec1_sched.assigned_hours, 3.0)
        self.assertEqual(dec1_sched.shift_net_hours, 8.0)
        self.assertEqual(dec1_sched.buffer_hours, 5.0)
        self.assertFalse(dec1_sched.has_conflict)

        # Process assignments & workload summary
        work_count = mapped.summary.status_counts["WORK"]
        self.assertEqual(len(mapped.assignments), work_count)
        self.assertEqual(mapped.assignments[0].brand_name, "Brand 1")
        self.assertEqual(mapped.assignments[0].role_label, "PRIMARY")
        w_e1 = mapped.employee_workloads["E001"]
        self.assertEqual(w_e1.work_days, work_count)
        self.assertEqual(w_e1.leave_days, 1)
        self.assertEqual(w_e1.holiday_days, 1)
        self.assertEqual(w_e1.weekly_off_days, 2)  # Dec 4 and Dec 18 (Dec 11=LEAVE, Dec 25=HOLIDAY)
        self.assertAlmostEqual(w_e1.total_shift_net_hours, work_count * 8.0, places=2)
        self.assertAlmostEqual(w_e1.total_allocated_workload_hours, work_count * 3.0, places=2)
        self.assertAlmostEqual(w_e1.total_buffer_hours, work_count * 5.0, places=2)

        # Coverage mapping
        self.assertEqual(len(mapped.coverage_results), 31)
        dec1_cov = next(c for c in mapped.coverage_results if c.work_date == date(2026, 12, 1))
        self.assertTrue(dec1_cov.is_operating)
        self.assertEqual(dec1_cov.coverage_status, "MET")
        self.assertEqual(dec1_cov.assigned_staff, 1)
        dec31_cov = next(c for c in mapped.coverage_results if c.work_date == date(2026, 12, 31))
        self.assertFalse(dec31_cov.is_operating)
        self.assertEqual(dec31_cov.coverage_status, "CLOSED")

        # Replacement-off remains strictly pending manager selection
        self.assertEqual(len(mapped.replacement_off_requirements), 1)
        self.assertEqual(mapped.replacement_off_requirements[0].status, "PENDING_MANAGER_SELECTION")
        self.assertFalse(mapped.replacement_off_requirements[0].auto_approved_comp_off)

        # Preferences and pre-solver disclosures cleanly separated from errors/shortages
        self.assertEqual(len(mapped.hard_constraint_errors), 0)
        self.assertEqual(len(mapped.diagnostic_shortages), 0)
        self.assertEqual(
            {c.conflict_code for c in mapped.warnings},
            {"FIXED_OFF_CONCURRENT_WITH_LEAVE", "UNRESOLVED_HOLIDAY_ON_FIXED_OFF"},
        )
        self.assertEqual(len(mapped.preference_conflicts), 1)
        self.assertEqual(mapped.preference_conflicts[0].conflict_code, "PREFERENCE_OFF_UNMET")
        self.assertEqual(mapped.preference_conflicts[0].severity, "INFO")

    def test_02_conflict_deduplication_across_stages(self):
        """Issues reported simultaneously by data_loader, pre_solver, model_builder, solver, and validator deduplicate cleanly."""
        data = build_valid_fixture(2027, 1)
        data.warnings.append(
            DataLoaderWarning(
                code="HISTORICAL_REST_DATA_MISSING",
                severity="WARNING",
                message="Previous month roster unpublished.",
            )
        )
        data.absences[("E001", date(2027, 1, 11))] = AbsenceRecord(
            "E001",
            date(2027, 1, 11),
            "LEAVE",
            "LR1",
            "leave_requests",
            overlapping_source_ids=["CO1"],
        )
        prior_ctx = {
            "E001": PriorMonthEmployeeContext(
                employee_id="E001",
                has_published_history=True,
                boundary_week_prior_days=4,
                boundary_week_prior_weekly_cap_minutes=None,
            )
        }

        cfg = ModelConfig(mode="DIAGNOSTIC")
        pre_res = validate_scheduling_data(data)
        solve_res = solve_roster_model(
            build_roster_model(data, cfg, prior_month_context=prior_ctx),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        val_res = validate_roster_solution(data, solve_res, cfg, prior_month_context=prior_ctx)

        mapped = map_roster_result(data, solve_res, val_res, pre_solver_result=pre_res)

        # HISTORICAL_REST_DATA_MISSING, OVERLAPPING_ABSENCE_RECORDS, HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED
        # must each appear EXACTLY ONCE with merged source_stages!
        hist_rest = [c for c in mapped.conflicts if c.conflict_code == "HISTORICAL_REST_DATA_MISSING"]
        self.assertEqual(len(hist_rest), 1)
        self.assertGreaterEqual(len(hist_rest[0].source_stages), 2)

        overlap_abs = [c for c in mapped.conflicts if c.conflict_code == "OVERLAPPING_ABSENCE_RECORDS"]
        self.assertEqual(len(overlap_abs), 1)

        hist_cap = [c for c in mapped.conflicts if c.conflict_code == "HISTORICAL_BOUNDARY_CAPACITY_UNVERIFIED"]
        self.assertEqual(len(hist_cap), 1)
        self.assertEqual(set(hist_cap[0].source_stages), {"model_builder", "independent_validator"})

        # Jan 11 diagnostic shortage + independent COVERAGE_UNDERSTAFFED merged into ONE DIAGNOSTIC_SHORTAGE
        jan11_short = [c for c in mapped.conflicts if c.conflict_date == date(2027, 1, 11) and c.conflict_category == "DIAGNOSTIC_SHORTAGE"]
        self.assertEqual(len(jan11_short), 1)
        self.assertEqual(jan11_short[0].conflict_code, "COVERAGE_SHORTAGE_HEADCOUNT")
        self.assertEqual(set(jan11_short[0].source_stages), {"solver_diagnostic", "independent_validator"})
        self.assertEqual(len([c for c in mapped.conflicts if c.conflict_code == "COVERAGE_UNDERSTAFFED"]), 0)

        # DB VARCHAR(50) safety check across all mapped conflicts
        self.assertTrue(all(len(c.conflict_code) <= MAX_CONFLICT_CODE_LENGTH for c in mapped.conflicts))

    def test_03_unvalidated_or_failed_validation_never_publishable(self):
        """Missing validation, failed validation, or validation mode mismatch strictly block publishing."""
        data = _build_strict_feasible_fixture()
        cfg = ModelConfig(mode="STRICT")
        solve_res = solve_roster_model(
            build_roster_model(data, cfg), SolverExecutionConfig(max_time_in_seconds=10.0)
        )

        # Case A: Independent validation skipped / None
        unvalidated = map_roster_result(data, solve_res, validation_result=None)
        self.assertFalse(unvalidated.independent_validation_completed)
        self.assertEqual(unvalidated.validation_status, "NOT_VALIDATED")
        self.assertFalse(unvalidated.is_valid)
        self.assertFalse(unvalidated.is_publishable)
        self.assertEqual(unvalidated.recommended_run_status, "FAILED")
        self.assertIn("INDEPENDENT_VALIDATION_MISSING", {c.conflict_code for c in unvalidated.hard_constraint_errors})

        # Case B: Spoofed OPTIMAL STRICT solve rejected by Step 6 due to qualification gap
        failed_val = validate_roster_solution(
            data, solve_res, cfg, employee_qualifications={"E001": set()}
        )
        mapped_failed = map_roster_result(data, solve_res, failed_val)
        self.assertEqual(mapped_failed.solver_status, "OPTIMAL")
        self.assertEqual(mapped_failed.validation_status, "FAILED")
        self.assertFalse(mapped_failed.is_valid)
        self.assertFalse(mapped_failed.is_publishable)
        self.assertEqual(mapped_failed.recommended_run_status, "FAILED")
        self.assertGreater(len(mapped_failed.hard_constraint_errors), 0)
        self.assertTrue(any(ds.has_conflict for ds in mapped_failed.day_schedules))

        # Case C: Validation mode mismatch
        wrong_val = deepcopy(failed_val)
        wrong_val.mode = "DIAGNOSTIC"
        mismatched = map_roster_result(data, solve_res, wrong_val)
        self.assertFalse(mismatched.is_publishable)
        self.assertIn("VALIDATION_MODE_MISMATCH", {c.conflict_code for c in mismatched.hard_constraint_errors})

    def test_04_diagnostic_never_publishable_and_live_december_2026_mapping(self):
        """Zero-shortage DIAGNOSTIC and live PostgreSQL Dec 2026 STRICT/DIAGNOSTIC map accurately and stay non-publishable."""
        # Zero-shortage DIAGNOSTIC must remain non-publishable
        data_ok = _build_strict_feasible_fixture()
        diag_cfg = ModelConfig(mode="DIAGNOSTIC")
        diag_ok_solve = solve_roster_model(
            build_roster_model(data_ok, diag_cfg), SolverExecutionConfig(max_time_in_seconds=10.0)
        )
        diag_ok_val = validate_roster_solution(data_ok, diag_ok_solve, diag_cfg)
        mapped_diag_ok = map_roster_result(data_ok, diag_ok_solve, diag_ok_val)
        self.assertTrue(mapped_diag_ok.is_valid)
        self.assertEqual(mapped_diag_ok.validation_status, "PASSED_WITH_WARNINGS")
        self.assertFalse(mapped_diag_ok.is_publishable)

        # Understaffed fixture -> STRICT INFEASIBLE + DIAGNOSTIC shortages mapped without duplication
        data_short = _build_strict_feasible_fixture()
        data_short.coverage_requirements[("B001", "P001")][0].minimum_staff = 2
        data_short.coverage_requirements[("B001", "P001")][0].maximum_staff = 2
        for d in data_short.dates:
            if ("B001", "P001") in data_short.operating_processes.get(d, set()):
                data_short.daily_coverage[("B001", "P001", d)] = (2, 2, 3.0)

        strict_cfg = ModelConfig(mode="STRICT")
        infeas_solve = solve_roster_model(build_roster_model(data_short, strict_cfg))
        infeas_val = validate_roster_solution(data_short, infeas_solve, strict_cfg)
        mapped_infeas = map_roster_result(data_short, infeas_solve, infeas_val)
        self.assertEqual(mapped_infeas.solver_status, "INFEASIBLE")
        self.assertEqual(mapped_infeas.recommended_run_status, "INFEASIBLE")
        self.assertFalse(mapped_infeas.is_publishable)
        self.assertEqual(mapped_infeas.day_schedules, [])

        short_diag_solve = solve_roster_model(
            build_roster_model(data_short, diag_cfg),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        short_diag_val = validate_roster_solution(data_short, short_diag_solve, diag_cfg)
        mapped_short_diag = map_roster_result(data_short, short_diag_solve, short_diag_val)
        self.assertFalse(mapped_short_diag.is_publishable)
        self.assertEqual(len(mapped_short_diag.diagnostic_shortages), len(short_diag_solve.coverage_shortages))
        self.assertGreater(mapped_short_diag.summary.total_shortage_headcount, 0)

        # Live DB Dec 2026 -> STRICT FEASIBLE/publishable & DIAGNOSTIC zero-shortage non-publishable
        engine = create_engine(settings.DATABASE_URL)
        with Session(engine) as session:
            db_data = load_scheduling_data(session, 2026, 12)
        engine.dispose()

        strict_db_cfg = ModelConfig(mode="STRICT", max_brands_per_employee_per_day=2)
        strict_solve = solve_roster_model(
            build_roster_model(db_data, strict_db_cfg),
            SolverExecutionConfig(max_time_in_seconds=25.0, stage_time_limits={1: 10.0, 2: 10.0, 3: 3.0, 4: 2.0}, num_workers=8),
        )
        strict_val = validate_roster_solution(db_data, strict_solve, strict_db_cfg)
        mapped_strict = map_roster_result(db_data, strict_solve, strict_val)
        self.assertIn(mapped_strict.solver_status, ("OPTIMAL", "FEASIBLE"))
        self.assertTrue(mapped_strict.is_valid)
        self.assertTrue(mapped_strict.is_publishable)
        self.assertEqual(mapped_strict.summary.total_day_schedules, 30 * 31)
        self.assertEqual(len(mapped_strict.hard_constraint_errors), 0)

        diag_solve = solve_roster_model(
            build_roster_model(db_data, diag_cfg),
            SolverExecutionConfig(
                max_time_in_seconds=12.0,
                stage_time_limits={0: 6.0, 1: 1.5, 2: 1.5, 3: 1.5, 4: 1.5},
                num_workers=8,
            ),
        )
        diag_val = validate_roster_solution(db_data, diag_solve, diag_cfg)
        mapped_diag = map_roster_result(db_data, diag_solve, diag_val)

        self.assertEqual(mapped_diag.solver_status, diag_solve.status)
        self.assertFalse(mapped_diag.is_publishable)
        self.assertEqual(mapped_diag.summary.total_day_schedules, 30 * 31)
        self.assertEqual(len(mapped_diag.diagnostic_shortages), 0)
        self.assertEqual(mapped_diag.summary.total_shortage_headcount, 0)
        self.assertEqual(len(mapped_diag.hard_constraint_errors), 0)
        self.assertIn("DIAGNOSTIC_MODE_NOT_PUBLISHABLE", {c.conflict_code for c in mapped_diag.warnings})
        self.assertTrue(all(len(c.conflict_code) <= MAX_CONFLICT_CODE_LENGTH for c in mapped_diag.conflicts))


if __name__ == "__main__":
    unittest.main(verbosity=2)
