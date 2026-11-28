"""Tests for PRIMARY, TEMPORARY, and BACKUP assignment handling & lexicographic priority.

Covers:
1. PRIMARY selected first when PRIMARY, TEMPORARY, and BACKUP are all available.
2. TEMPORARY selected when PRIMARY is unavailable (and preferred over BACKUP).
3. BACKUP selected only when PRIMARY + TEMPORARY cannot satisfy required coverage.
4. TEMPORARY excluded outside effective dates (model_builder, validator, manual override).
5. BACKUP not unnecessarily scheduled when PRIMARY alone covers demand.
6. Multiple eligible employees used when minimum_staff requires them (no double counting).
7. Original assignment type ('TEMPORARY') preserved through solver, mapper, DB persistence,
   retrieval, manual overrides, and same-month date-scoped role transitions.
8. Multi-brand, capacity, weekly-off, availability, and DB CHECK constraints enforced.
"""

from copy import deepcopy
from datetime import date, time
import os
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.security import create_access_token
from app.db.session import SessionLocal
from app.main import app
from app.models.auth import AppUser
from app.models.master import EmployeeAssignment
from app.models.roster import RosterAssignment, RosterChangeLog
from app.solver.data_loader import (
    AbsenceRecord,
    AssignmentData,
    BrandData,
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    PublicHolidayData,
    WeeklyOffPolicyData,
    WorkingRuleData,
)
from app.solver.independent_validator import validate_roster_solution
from app.solver.lexicographic_solver import SolverExecutionConfig, solve_roster_model
from app.solver.model_builder import ModelConfig, build_roster_model
from app.solver.result_mapper import map_roster_result
from app.tests.test_roster_overrides_api import _build_override_fixture


def _build_three_tier_dec2026_fixture(
    min_staff: int = 1,
    max_staff: int = 3,
    temp_valid_from: date = date(2026, 12, 1),
    temp_valid_to: date | None = date(2026, 12, 31),
    absences: dict | None = None,
):
    """Build Dec 2026 3-employee fixture using real PG IDs: E001(PRIMARY), E002(TEMPORARY), E029(BACKUP)."""
    data = _build_override_fixture("STRICT")

    data.employees["E002"] = EmployeeData(
        "E002", "EMP002", "Temp Employee", "e002@datastraw.in", "POD01", 8.0, 48.0
    )
    cap1 = CapacityData("CAP001", "E001", 8.0, 48.0, 12.0, date(2026, 1, 1), None, False)
    cap2 = CapacityData("CAP002", "E002", 8.0, 48.0, 12.0, date(2026, 1, 1), None, False)
    cap3 = CapacityData("CAP029", "E029", 8.0, 48.0, 12.0, date(2026, 1, 1), None, False)
    data.capacities = {"E001": cap1, "E002": cap2, "E029": cap3}
    data.capacity_records = {"E001": [cap1], "E002": [cap2], "E029": [cap3]}
    data.daily_capacity = {
        (emp, d): {"E001": cap1, "E002": cap2, "E029": cap3}[emp]
        for emp in ("E001", "E002", "E029")
        for d in data.dates
    }

    pol1 = WeeklyOffPolicyData("WOP001", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True)
    pol2 = WeeklyOffPolicyData("WOP002", "E002", 1, "FIXED", [4], date(2026, 1, 1), None, True)
    pol3 = WeeklyOffPolicyData("WOP029", "E029", 1, "FIXED", [4], date(2026, 1, 1), None, True)
    data.weekly_off_policies = {"E001": pol1, "E002": pol2, "E029": pol3}
    data.weekly_off_policy_records = {"E001": [pol1], "E002": [pol2], "E029": [pol3]}
    data.daily_weekly_off_policy = {
        (emp, d): {"E001": pol1, "E002": pol2, "E029": pol3}[emp]
        for emp in ("E001", "E002", "E029")
        for d in data.dates
    }

    data.working_rules = {("B001", "P001"): data.working_rules[("B001", "P001")]}
    data.coverage_requirements = {
        ("B001", "P001"): [
            CoverageRequirementData("COV1", "B001", "P001", min_staff, max_staff, 3.0, 180, date(2026, 1, 1), None)
        ]
    }
    data.daily_coverage = {}
    data.operating_processes = {d: set() for d in data.dates}
    for d in data.dates:
        if d.weekday() in (4, 6) or d == date(2026, 12, 31):
            continue
        data.operating_processes[d].add(("B001", "P001"))
        data.daily_coverage[("B001", "P001", d)] = (min_staff, max_staff, 3.0)

    a_prim = AssignmentData("A1", "E001", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True)
    a_temp = AssignmentData("A2", "E002", "B001", "P001", "TEMPORARY", False, False, 1, temp_valid_from, temp_valid_to, True)
    a_bkp = AssignmentData("A3", "E029", "B001", "P001", "BACKUP", True, False, 2, date(2026, 1, 1), None, True)
    data.assignments = [a_prim, a_temp, a_bkp]

    data.eligible_brand_processes = {
        "E001": {("B001", "P001")},
        "E002": {("B001", "P001")},
        "E029": {("B001", "P001")},
    }
    data.role_is_backup = {
        ("E001", "B001", "P001"): False,
        ("E002", "B001", "P001"): False,
        ("E029", "B001", "P001"): True,
    }
    data.daily_eligibility = {}
    data.daily_assignment_type = {}
    for emp_id in ("E001", "E002", "E029"):
        for d in data.dates:
            data.daily_eligibility[(emp_id, d)] = set()
    for a in data.assignments:
        for d in data.dates:
            if a.valid_from <= d and (a.valid_to is None or a.valid_to >= d):
                data.daily_eligibility[(a.employee_id, d)].add((a.brand_id, a.process_id))
                data.daily_assignment_type[(a.employee_id, d, a.brand_id, a.process_id)] = a.assignment_type

    data.absences = dict(absences or {})
    return data


class TestAssignmentTypesAndPriority(unittest.TestCase):
    """Comprehensive tests for PRIMARY > TEMPORARY > BACKUP priority, date scoping & preservation."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        ops = cls.db.query(AppUser).filter(AppUser.username == "ops_manager").first()
        if ops is None:
            raise RuntimeError("Seeded ops_manager missing.")
        cls.ops_headers = {
            "Authorization": f"Bearer {create_access_token(subject='ops_manager', role='OPERATIONS_MANAGER')}"
        }

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self._created_run_ids = []

    def tearDown(self):
        self.db.rollback()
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

    def _solve_and_validate(self, data, quals=None, model_config=None):
        cfg = model_config or ModelConfig(mode="STRICT")
        built = build_roster_model(data, cfg)
        solve_res = solve_roster_model(built, SolverExecutionConfig(max_time_in_seconds=15.0))
        resolved_quals = quals or {"E001": {"P001"}, "E002": {"P001"}, "E029": {"P001"}}
        val_res = validate_roster_solution(
            data, solve_res, cfg, employee_qualifications=resolved_quals
        )
        return solve_res, val_res

    def test_01_primary_selected_first_and_backup_or_temporary_unused_when_primary_suffices(self):
        """Req 1 & 5: When all 3 resources are available, PRIMARY alone satisfies coverage (0 TEMPORARY, 0 BACKUP)."""
        data = _build_three_tier_dec2026_fixture(min_staff=1, max_staff=3)
        solve_res, val_res = self._solve_and_validate(data)

        self.assertTrue(val_res.is_valid, val_res.blocking_errors)
        self.assertTrue(val_res.is_publishable)
        self.assertEqual({a.employee_id for a in solve_res.assignments}, {"E001"})
        self.assertEqual({a.assignment_role for a in solve_res.assignments}, {"PRIMARY"})
        self.assertEqual(solve_res.statistics.total_temporary_allocations, 0)
        self.assertEqual(solve_res.statistics.total_backup_allocations, 0)

    def test_02_temporary_selected_when_primary_unavailable_and_preferred_over_backup(self):
        """Req 2 & 3: TEMPORARY covers PRIMARY leave inside effective dates; BACKUP covers outside TEMPORARY window."""
        absences = {
            ("E001", date(2026, 12, 10)): AbsenceRecord("E001", date(2026, 12, 10), "LEAVE", "LR1", "leave_requests"),
            ("E001", date(2026, 12, 17)): AbsenceRecord("E001", date(2026, 12, 17), "LEAVE", "LR2", "leave_requests"),
        }
        # TEMPORARY valid only Dec 8 .. Dec 14
        data = _build_three_tier_dec2026_fixture(
            min_staff=1,
            max_staff=3,
            temp_valid_from=date(2026, 12, 8),
            temp_valid_to=date(2026, 12, 14),
            absences=absences,
        )
        solve_res, val_res = self._solve_and_validate(data)
        self.assertTrue(val_res.is_valid, val_res.blocking_errors)
        self.assertTrue(val_res.is_publishable)

        by_date = {a.work_date: (a.employee_id, a.assignment_role) for a in solve_res.assignments}
        # On Dec 10 (inside TEMPORARY window): E002 TEMPORARY beats E029 BACKUP
        self.assertEqual(by_date[date(2026, 12, 10)], ("E002", "TEMPORARY"))
        # On Dec 17 (outside TEMPORARY window): only E029 BACKUP is eligible -> BACKUP covers
        self.assertEqual(by_date[date(2026, 12, 17)], ("E029", "BACKUP"))
        # Other operating days use E001 PRIMARY
        self.assertEqual(by_date[date(2026, 12, 2)], ("E001", "PRIMARY"))
        self.assertEqual(solve_res.statistics.total_temporary_allocations, 1)
        self.assertEqual(solve_res.statistics.total_backup_allocations, 1)

    def test_03_temporary_rejected_outside_effective_dates_in_validator_and_overrides(self):
        """Req 4: Using TEMPORARY outside valid_from..valid_to is rejected by model, validator, and manual overrides."""
        data = _build_three_tier_dec2026_fixture(
            min_staff=1,
            max_staff=3,
            temp_valid_from=date(2026, 12, 8),
            temp_valid_to=date(2026, 12, 14),
        )
        # Ensure built CP-SAT model created NO y-variable for E002 outside Dec 8..14
        built = build_roster_model(data, ModelConfig(mode="STRICT"))
        self.assertNotIn(("E002", date(2026, 12, 2), "B001", "P001"), built.y)
        self.assertIn(("E002", date(2026, 12, 10), "B001", "P001"), built.y)
        self.assertNotIn(("E002", date(2026, 12, 17), "B001", "P001"), built.y)

        solve_res, _ = self._solve_and_validate(data)
        # Forge an out-of-window assignment for E002 on Dec 2 -> validator must reject
        bad_solve = deepcopy(solve_res)
        ds_dec2_e2 = next(ds for ds in bad_solve.day_schedules if ds.employee_id == "E002" and ds.work_date == date(2026, 12, 2))
        ds_dec2_e2.status = "WORK"
        ds_dec2_e2.shift_id = "SH001"
        ds_dec2_e2.assigned_hours = 3.0
        ds_dec2_e2.assigned_minutes = 180
        asg_out = deepcopy(bad_solve.assignments[0])
        asg_out.employee_id = "E002"
        asg_out.work_date = date(2026, 12, 2)
        asg_out.assignment_role = "TEMPORARY"
        asg_out.is_backup = False
        bad_solve.assignments.append(asg_out)

        val_bad = validate_roster_solution(
            data, bad_solve, ModelConfig(mode="STRICT"), employee_qualifications={"E001": {"P001"}, "E002": {"P001"}, "E029": {"P001"}}
        )
        self.assertFalse(val_bad.is_valid)
        self.assertIn("INELIGIBLE_PROCESS_ASSIGNMENT", val_bad.error_codes)

        # Persist clean run, then test PUT /overrides trying to add E002 on Dec 2 (out of window)
        quals = {"E001": {"P001"}, "E002": {"P001"}, "E029": {"P001"}}
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications", return_value=quals
        ):
            gen_resp = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
        self.assertEqual(gen_resp.status_code, 200, gen_resp.text)
        run_id = gen_resp.json()["roster_run_id"]
        self._created_run_ids.append(run_id)

        with patch("app.solver.override_service.load_scheduling_data", return_value=data), patch(
            "app.solver.override_service._load_active_employee_qualifications", return_value=quals
        ):
            ovr_resp = self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={
                    "edits": [
                        {
                            "edit_type": "DAY_STATUS",
                            "employee_id": "E002",
                            "work_date": "2026-12-02",
                            "status": "WORK",
                            "shift_id": "SH001",
                            "assignments": [{"brand_id": "B001", "process_id": "P001", "role_label": "TEMPORARY"}],
                        }
                    ]
                },
                headers=self.ops_headers,
            )
        self.assertEqual(ovr_resp.status_code, 422)
        self.assertIn("INELIGIBLE_PROCESS_ASSIGNMENT", {v["code"] for v in ovr_resp.json()["detail"]["violations"]})

    def test_04_multiple_staff_and_headcount_no_double_count(self):
        """Req 6: min_staff=2 selects PRIMARY + TEMPORARY (not BACKUP); min_staff=3 uses all three."""
        data2 = _build_three_tier_dec2026_fixture(min_staff=2, max_staff=3)
        solve2, val2 = self._solve_and_validate(data2)
        self.assertTrue(val2.is_valid, val2.blocking_errors)
        self.assertEqual({a.employee_id for a in solve2.assignments}, {"E001", "E002"})
        self.assertEqual(solve2.statistics.total_backup_allocations, 0)
        self.assertEqual(solve2.statistics.total_temporary_allocations, len(solve2.assignments) // 2)

        data3 = _build_three_tier_dec2026_fixture(min_staff=3, max_staff=3)
        solve3, val3 = self._solve_and_validate(data3)
        self.assertTrue(val3.is_valid, val3.blocking_errors)
        self.assertEqual({a.employee_id for a in solve3.assignments}, {"E001", "E002", "E029"})
        mapped3 = map_roster_result(data3, solve3, val3)
        self.assertEqual(mapped3.summary.primary_assignments, mapped3.summary.temporary_assignments)
        self.assertEqual(mapped3.summary.primary_assignments, mapped3.summary.backup_assignments)

    def test_05_temporary_preserved_in_persistence_retrieval_overrides_and_date_transitions(self):
        """Req 7: TEMPORARY persisted/retrieved distinctly from PRIMARY, including mid-month effective transitions."""
        absences = {
            ("E001", date(2026, 12, 10)): AbsenceRecord("E001", date(2026, 12, 10), "LEAVE", "LR1", "leave_requests"),
            ("E001", date(2026, 12, 22)): AbsenceRecord("E001", date(2026, 12, 22), "LEAVE", "LR2", "leave_requests"),
        }
        # Construct E002 having non-overlapping TEMPORARY (Dec 1..15) and PRIMARY (Dec 16..31) for (B001, P001)!
        data = _build_three_tier_dec2026_fixture(min_staff=1, max_staff=3, absences=absences)
        a_temp = AssignmentData("A2_EARLY", "E002", "B001", "P001", "TEMPORARY", False, False, 1, date(2026, 12, 1), date(2026, 12, 15), True)
        a_prim2 = AssignmentData("A2_LATE", "E002", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 12, 16), None, True)
        data.assignments = [data.assignments[0], a_temp, a_prim2, data.assignments[2]]
        # Rebuild daily_assignment_type from date ranges (date-scoped, no overwrite!)
        data.daily_assignment_type = {}
        data.daily_eligibility = {(emp, d): set() for emp in ("E001", "E002", "E029") for d in data.dates}
        for a in data.assignments:
            for d in data.dates:
                if a.valid_from <= d and (a.valid_to is None or a.valid_to >= d):
                    data.daily_eligibility[(a.employee_id, d)].add((a.brand_id, a.process_id))
                    data.daily_assignment_type[(a.employee_id, d, a.brand_id, a.process_id)] = a.assignment_type

        quals = {"E001": {"P001"}, "E002": {"P001"}, "E029": {"P001"}}
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications", return_value=quals
        ):
            gen_resp = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "roster_name": "Temp Transition Test", "max_time_in_seconds": 15.0},
                headers=self.ops_headers,
            )
        self.assertEqual(gen_resp.status_code, 200, gen_resp.text)
        gen_body = gen_resp.json()
        run_id = gen_body["roster_run_id"]
        self._created_run_ids.append(run_id)

        # Verify persisted PostgreSQL rows & retrieval API preserve TEMPORARY on Dec 10 and PRIMARY on Dec 22!
        db_dec10 = self.db.query(RosterAssignment).filter(
            RosterAssignment.roster_run_id == run_id,
            RosterAssignment.employee_id == "E002",
            RosterAssignment.work_date == date(2026, 12, 10),
        ).one()
        self.assertEqual(db_dec10.assignment_role, "TEMPORARY")

        detail = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        dec10_api = next(a for a in detail["assignments"] if a["work_date"] == "2026-12-10")
        self.assertEqual(dec10_api["employee_id"], "E002")
        self.assertEqual(dec10_api["assignment_role"], "TEMPORARY")
        self.assertEqual(dec10_api["role_label"], "TEMPORARY")
        self.assertEqual(dec10_api["role_source"], "SNAPSHOT")
        self.assertFalse(dec10_api["is_backup"])

        dec22_api = next(a for a in detail["assignments"] if a["work_date"] == "2026-12-22" and a["employee_id"] == "E002")
        self.assertEqual(dec22_api["assignment_role"], "PRIMARY")
        self.assertEqual(dec22_api["role_label"], "PRIMARY")
        self.assertGreaterEqual(detail["summary"]["temporary_assignments"], 1)

        # Manual override: add E002 on Dec 2 (TEMPORARY) cleanly, and reject mismatched role_label='PRIMARY' on Dec 2
        with patch("app.solver.override_service.load_scheduling_data", return_value=data), patch(
            "app.solver.override_service._load_active_employee_qualifications", return_value=quals
        ):
            bad_role = self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={
                    "edits": [
                        {
                            "edit_type": "DAY_STATUS",
                            "employee_id": "E002",
                            "work_date": "2026-12-02",
                            "status": "WORK",
                            "shift_id": "SH001",
                            "assignments": [{"brand_id": "B001", "process_id": "P001", "role_label": "PRIMARY"}],
                        }
                    ]
                },
                headers=self.ops_headers,
            )
            self.assertEqual(bad_role.status_code, 422)
            self.assertIn("ASSIGNMENT_ROLE_NOT_PERMITTED", {v["code"] for v in bad_role.json()["detail"]["violations"]})

            good_temp = self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={
                    "edits": [
                        {
                            "edit_type": "DAY_STATUS",
                            "employee_id": "E002",
                            "work_date": "2026-12-02",
                            "status": "WORK",
                            "shift_id": "SH001",
                            "assignments": [{"brand_id": "B001", "process_id": "P001", "role_label": "TEMPORARY"}],
                        }
                    ]
                },
                headers=self.ops_headers,
            )
        self.assertEqual(good_temp.status_code, 200, good_temp.text)
        dec2_e2 = next(a for a in good_temp.json()["assignments"] if a["work_date"] == "2026-12-02" and a["employee_id"] == "E002")
        self.assertEqual(dec2_e2["assignment_role"], "TEMPORARY")
        self.assertEqual(dec2_e2["role_label"], "TEMPORARY")

        # PostgreSQL CHECK constraint directly allows PRIMARY, BACKUP, TEMPORARY and rejects invalid string
        for valid_r in ("PRIMARY", "BACKUP", "TEMPORARY"):
            self.db.execute(
                text(
                    "UPDATE roster_assignments SET assignment_role = :r "
                    "WHERE roster_assignment_id = :aid"
                ),
                {"r": valid_r, "aid": dec2_e2["roster_assignment_id"]},
            )
        with self.assertRaises(IntegrityError):
            self.db.execute(
                text(
                    "UPDATE roster_assignments SET assignment_role = 'INVALID_TYPE' "
                    "WHERE roster_assignment_id = :aid"
                ),
                {"aid": dec2_e2["roster_assignment_id"]},
            )
        self.db.rollback()

    def test_06_hard_constraints_never_violated_for_priority_order(self):
        """Req 8: Multi-brand cap, daily capacity, fixed weekly off, and absence still bind over PRIMARY/TEMPORARY."""
        # Single-brand immersion (allow_multi_brand_per_shift=False) + 2 brands operating -> E001 can only hold 1 brand,
        # so E002 (TEMPORARY) covers the 2nd brand; and on E001/E002 fixed Friday off (Dec 4), neither works!
        data = _build_three_tier_dec2026_fixture(min_staff=1, max_staff=3)
        data.brands["B002"] = BrandData("B002", "BR-002", "Brand 2", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
        wr_b2 = [deepcopy(r) for r in data.working_rules[("B001", "P001")]]
        for r in wr_b2:
            r.brand_id = "B002"
            r.working_rule_id = f"B2_{r.working_rule_id}"
        data.working_rules[("B002", "P001")] = wr_b2
        data.coverage_requirements[("B002", "P001")] = [
            CoverageRequirementData("COV2", "B002", "P001", 1, 2, 3.0, 180, date(2026, 1, 1), None)
        ]
        for d in data.dates:
            if ("B001", "P001") in data.operating_processes[d]:
                data.operating_processes[d].add(("B002", "P001"))
                data.daily_coverage[("B002", "P001", d)] = (1, 2, 3.0)
        a_e1_b2 = AssignmentData("A1_B2", "E001", "B002", "P001", "PRIMARY", False, True, 2, date(2026, 1, 1), None, True)
        a_e2_b2 = AssignmentData("A2_B2", "E002", "B002", "P001", "TEMPORARY", False, False, 1, date(2026, 1, 1), None, True)
        data.assignments.extend([a_e1_b2, a_e2_b2])
        data.eligible_brand_processes["E001"].add(("B002", "P001"))
        data.eligible_brand_processes["E002"].add(("B002", "P001"))
        for d in data.dates:
            data.daily_eligibility[("E001", d)].add(("B002", "P001"))
            data.daily_eligibility[("E002", d)].add(("B002", "P001"))
            data.daily_assignment_type[("E001", d, "B002", "P001")] = "PRIMARY"
            data.daily_assignment_type[("E002", d, "B002", "P001")] = "TEMPORARY"

        solve_res, val_res = self._solve_and_validate(
            data,
            model_config=ModelConfig(mode="STRICT", allow_multi_brand_per_shift=False),
        )
        self.assertTrue(val_res.is_valid, val_res.blocking_errors)
        # Neither E001 nor E002 worked on fixed off Friday Dec 4
        for ds in solve_res.day_schedules:
            if ds.work_date == date(2026, 12, 4):
                self.assertEqual(ds.status, "WEEKLY_OFF")
        # Each employee holds at most 1 brand per day
        brands_per_emp_day = {}
        for a in solve_res.assignments:
            brands_per_emp_day.setdefault((a.employee_id, a.work_date), set()).add(a.brand_id)
        self.assertTrue(all(len(bs) <= 1 for bs in brands_per_emp_day.values()))


if __name__ == "__main__":
    unittest.main()
