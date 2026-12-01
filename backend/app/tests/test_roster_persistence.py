"""Database persistence tests for Module 3 Generated Rosters (Step 9).

Verifies atomic PostgreSQL persistence across `roster_runs`, `roster_day_schedules`,
`roster_assignments`, and `roster_conflicts`:
- Successful STRICT run persistence, FK linkage, non-auto-publish, and pending replacement offs
- INFEASIBLE, DIAGNOSTIC, and pre-solver/post-solve FAILED run persistence
- Full transaction rollback on DB/FK integrity failures (zero orphaned/partial rows)
- Repeated generation requests producing independent runs without overwrite
"""

from copy import deepcopy
from datetime import date
import json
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

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.main import app
from app.models.auth import AppUser
from app.models.roster import (
    RosterAssignment,
    RosterConflict,
    RosterDaySchedule,
    RosterRun,
)
from app.solver.data_loader import AbsenceRecord, PublicHolidayData, WeeklyOffPolicyData, WorkingRuleData
from app.solver.independent_validator import validate_roster_solution
from app.solver.lexicographic_solver import SolverExecutionConfig, solve_roster_model
from app.solver.model_builder import ModelConfig, build_roster_model
from app.solver.persistence import persist_mapped_roster_run
from app.solver.pre_solver_validator import validate_scheduling_data
from app.solver.result_mapper import map_roster_result
from app.tests.test_pre_solver_validator import build_valid_fixture


def _build_persist_strict_fixture():
    """Build a valid Dec 2026 fixture referencing real PostgreSQL E001/B001/P001/SH001 entities."""
    data = build_valid_fixture(2026, 12)
    req_hours = 3.0
    data.coverage_requirements[("B001", "P001")][0].required_hours_per_employee = req_hours
    data.coverage_requirements[("B001", "P001")][0].required_minutes_per_employee = 180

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


class TestRosterPersistence(unittest.TestCase):
    """Step 9 PostgreSQL transactional persistence test suite."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        u = cls.db.query(AppUser).filter(AppUser.username == "ops_manager").first()
        if not u:
            u = AppUser(
                username="ops_manager",
                email="ops@datastraw.in",
                hashed_password=hash_password("DataStraw@2026"),
                role="OPERATIONS_MANAGER",
                is_active=True,
            )
            cls.db.add(u)
            cls.db.commit()
        cls.ops_user_id = u.user_id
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

    def test_01_successful_strict_persistence_fk_links_and_pending_replacements(self):
        """Successful STRICT run persists run, schedules, assignments, conflicts cleanly without auto-publishing or creating comp-offs."""
        comp_offs_before = self.db.execute(text("SELECT COUNT(*) FROM comp_offs")).scalar()
        fixture = _build_persist_strict_fixture()

        with patch("app.solver.orchestrator.load_scheduling_data", return_value=fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            res = self.client.post(
                "/api/v1/rosters/generate",
                json={
                    "year": 2026,
                    "month": 12,
                    "mode": "STRICT",
                    "roster_name": "Dec 2026 Persist Check",
                    "max_time_in_seconds": 10.0,
                },
                headers=self.ops_headers,
            )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        run_id = body["roster_run_id"]
        self._created_run_ids.append(run_id)

        run_row = self.db.get(RosterRun, run_id)
        self.assertIsNotNone(run_row)
        self.assertEqual(run_row.roster_name, "Dec 2026 Persist Check")
        self.assertEqual(run_row.roster_month, date(2026, 12, 1))
        self.assertEqual(run_row.mode, "STRICT")
        self.assertEqual(run_row.status, "OPTIMAL")
        self.assertEqual(run_row.solver_status, "OPTIMAL")
        self.assertEqual(run_row.created_by_user_id, self.ops_user_id)
        self.assertIsNone(run_row.published_at)

        notes = json.loads(run_row.notes)
        self.assertTrue(notes["is_valid"])
        self.assertTrue(notes["is_publishable"])
        self.assertEqual(len(notes["replacement_off_requirements"]), 1)
        self.assertEqual(notes["replacement_off_requirements"][0]["status"], "PENDING_MANAGER_SELECTION")
        self.assertFalse(notes["replacement_off_requirements"][0]["auto_approved_comp_off"])

        # Child tables populated and linked cleanly via roster_run_id
        sched_rows = self.db.query(RosterDaySchedule).filter(RosterDaySchedule.roster_run_id == run_id).all()
        asg_rows = self.db.query(RosterAssignment).filter(RosterAssignment.roster_run_id == run_id).all()
        conf_rows = self.db.query(RosterConflict).filter(RosterConflict.roster_run_id == run_id).all()
        self.assertEqual(len(sched_rows), 31)
        self.assertEqual(len(asg_rows), len(body["assignments"]))
        self.assertEqual(len(conf_rows), len(body["conflicts"]))

        # Pending holiday replacement must NOT auto-create comp_offs rows
        comp_offs_after = self.db.execute(text("SELECT COUNT(*) FROM comp_offs")).scalar()
        self.assertEqual(comp_offs_after, comp_offs_before)

    def test_02_infeasible_diagnostic_and_failed_runs_persisted_cleanly(self):
        """INFEASIBLE STRICT, DIAGNOSTIC shortages, pre-solver FAILED, and live DB DIAGNOSTIC runs persist cleanly."""
        short_fixture = _build_persist_strict_fixture()
        short_fixture.coverage_requirements[("B001", "P001")][0].minimum_staff = 2
        short_fixture.coverage_requirements[("B001", "P001")][0].maximum_staff = 2
        for d in short_fixture.dates:
            if ("B001", "P001") in short_fixture.operating_processes.get(d, set()):
                short_fixture.daily_coverage[("B001", "P001", d)] = (2, 2, 3.0)

        with patch("app.solver.orchestrator.load_scheduling_data", return_value=short_fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            # 1. Understaffed STRICT -> INFEASIBLE persisted cleanly
            r_inf = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
            self.assertEqual(r_inf.status_code, 200)
            b_inf = r_inf.json()
            self._created_run_ids.append(b_inf["roster_run_id"])
            row_inf = self.db.get(RosterRun, b_inf["roster_run_id"])
            self.assertEqual(row_inf.status, "INFEASIBLE")
            self.assertEqual(row_inf.solver_status, "INFEASIBLE")
            self.assertIsNone(row_inf.published_at)
            self.assertFalse(json.loads(row_inf.notes)["is_publishable"])
            self.assertEqual(
                self.db.query(RosterDaySchedule).filter(RosterDaySchedule.roster_run_id == row_inf.roster_run_id).count(),
                0,
            )

            # 2. Understaffed DIAGNOSTIC -> FEASIBLE/OPTIMAL with persisted shortages & schedules, never publishable
            r_diag = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "DIAGNOSTIC", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
            self.assertEqual(r_diag.status_code, 200)
            b_diag = r_diag.json()
            self._created_run_ids.append(b_diag["roster_run_id"])
            row_diag = self.db.get(RosterRun, b_diag["roster_run_id"])
            self.assertEqual(row_diag.mode, "DIAGNOSTIC")
            self.assertIn(row_diag.status, ("OPTIMAL", "FEASIBLE"))
            self.assertIsNone(row_diag.published_at)
            self.assertFalse(json.loads(row_diag.notes)["is_publishable"])
            self.assertEqual(
                self.db.query(RosterDaySchedule).filter(RosterDaySchedule.roster_run_id == row_diag.roster_run_id).count(),
                31,
            )
            shortage_rows = (
                self.db.query(RosterConflict)
                .filter(
                    RosterConflict.roster_run_id == row_diag.roster_run_id,
                    RosterConflict.conflict_code == "COVERAGE_SHORTAGE_HEADCOUNT",
                )
                .all()
            )
            self.assertGreater(len(shortage_rows), 0)

        # 2b. Live DB DIAGNOSTIC -> FEASIBLE/OPTIMAL 930 day schedules, zero shortages, never publishable
        r_live_diag = self.client.post(
            "/api/v1/rosters/generate",
            json={
                "year": 2026,
                "month": 12,
                "mode": "DIAGNOSTIC",
                "max_time_in_seconds": 12.0,
                "stage_time_limits": {"0": 6.0, "1": 1.5, "2": 1.5, "3": 1.5, "4": 1.5},
            },
            headers=self.ops_headers,
        )
        self.assertEqual(r_live_diag.status_code, 200)
        b_live_diag = r_live_diag.json()
        self._created_run_ids.append(b_live_diag["roster_run_id"])
        row_live_diag = self.db.get(RosterRun, b_live_diag["roster_run_id"])
        self.assertFalse(json.loads(row_live_diag.notes)["is_publishable"])
        self.assertEqual(
            self.db.query(RosterDaySchedule).filter(RosterDaySchedule.roster_run_id == row_live_diag.roster_run_id).count(),
            30 * 31,
        )

        # 3. Pre-solver blocked attempt -> 422 + persisted FAILED run + conflict rows
        bad_fixture = _build_persist_strict_fixture()
        del bad_fixture.weekly_off_policies["E001"]
        del bad_fixture.weekly_off_policy_records["E001"]
        bad_fixture.unresolved_policy_employees.add("E001")
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=bad_fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            r_pre = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT"},
                headers=self.ops_headers,
            )
        self.assertEqual(r_pre.status_code, 422)
        pre_run_id = r_pre.json()["detail"]["roster_run_id"]
        self._created_run_ids.append(pre_run_id)
        row_pre = self.db.get(RosterRun, pre_run_id)
        self.assertEqual(row_pre.status, "FAILED")
        self.assertEqual(row_pre.solver_status, "PRE_SOLVER_FAILED")
        self.assertIsNone(row_pre.published_at)
        self.assertGreaterEqual(
            self.db.query(RosterConflict).filter(RosterConflict.roster_run_id == pre_run_id).count(),
            1,
        )

    def test_03_persistence_failure_rolls_back_atomically_zero_partial_rows(self):
        """FK IntegrityError during assignment/conflict insert rolls back the entire transaction cleanly."""
        runs_before = self.db.execute(text("SELECT COUNT(*) FROM roster_runs")).scalar()
        sched_before = self.db.execute(text("SELECT COUNT(*) FROM roster_day_schedules")).scalar()
        asg_before = self.db.execute(text("SELECT COUNT(*) FROM roster_assignments")).scalar()
        conf_before = self.db.execute(text("SELECT COUNT(*) FROM roster_conflicts")).scalar()

        # Build a valid mapped result first
        data = _build_persist_strict_fixture()
        cfg = ModelConfig(mode="STRICT")
        pre_res = validate_scheduling_data(data)
        solve_res = solve_roster_model(build_roster_model(data, cfg), SolverExecutionConfig(max_time_in_seconds=10.0))
        val_res = validate_roster_solution(data, solve_res, cfg, employee_qualifications={"E001": {"P001"}})
        mapped = map_roster_result(data, solve_res, val_res, pre_res)

        # Corrupt one assignment brand_id to a non-existent FK AFTER run + day_schedules flush
        corrupted = deepcopy(mapped)
        corrupted.assignments[0].brand_id = "NONEXISTENT_BRAND_FK"

        with self.assertRaises(IntegrityError):
            persist_mapped_roster_run(
                self.db,
                corrupted,
                roster_name="Rollback Verification Run",
                created_by_user_id=self.ops_user_id,
            )

        # Entire transaction rolled back: ZERO partial rows remain across all 4 tables!
        self.assertEqual(self.db.execute(text("SELECT COUNT(*) FROM roster_runs")).scalar(), runs_before)
        self.assertEqual(self.db.execute(text("SELECT COUNT(*) FROM roster_day_schedules")).scalar(), sched_before)
        self.assertEqual(self.db.execute(text("SELECT COUNT(*) FROM roster_assignments")).scalar(), asg_before)
        self.assertEqual(self.db.execute(text("SELECT COUNT(*) FROM roster_conflicts")).scalar(), conf_before)

    def test_04_repeated_generation_creates_independent_runs(self):
        """Repeated POST /api/v1/rosters/generate calls create distinct sequential roster_runs."""
        r1 = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "STRICT", "roster_name": "Run Alpha"},
            headers=self.ops_headers,
        )
        r2 = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "STRICT", "roster_name": "Run Beta"},
            headers=self.ops_headers,
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        id1 = r1.json()["roster_run_id"]
        id2 = r2.json()["roster_run_id"]
        self._created_run_ids.extend([id1, id2])

        self.assertNotEqual(id1, id2)
        self.assertGreater(id2, id1)
        row1 = self.db.get(RosterRun, id1)
        row2 = self.db.get(RosterRun, id2)
        self.assertIsNotNone(row1)
        self.assertIsNotNone(row2)
        self.assertEqual(row1.roster_name, "Run Alpha")
        self.assertEqual(row2.roster_name, "Run Beta")


if __name__ == "__main__":
    unittest.main(verbosity=2)

