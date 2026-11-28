"""Focused tests for PRIMARY/BACKUP assignment_role persistence & historical accuracy.

Covers:
1. Generated PRIMARY assignment persists assignment_role='PRIMARY' in PostgreSQL.
2. Generated BACKUP assignment persists assignment_role='BACKUP' in PostgreSQL.
3. Manual assignment changes (ADD, REPLACE, DAY_STATUS WORK, and preserved rows) persist assignment_role.
4. Retrieval API returns the stored assignment_role (role_source='SNAPSHOT').
5. Mutating master `employee_assignments` later does NOT alter historical retrieved roster roles.
6. Unsupported role values are rejected at API, validator, and PostgreSQL CHECK constraint levels.
7. Legacy `roster_assignments` rows with assignment_role=NULL are returned as role_label='UNKNOWN'
   with metadata_warning and never silently defaulted to PRIMARY or marked publishable.
8. Transaction rollback works cleanly if persistence fails on an invalid role snapshot.
9. Audit logs (`before_data`/`after_data`) stay consistent with persisted role snapshots.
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
    AssignmentData,
    BrandData,
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
)
from app.solver.independent_validator import validate_roster_solution
from app.solver.lexicographic_solver import SolverExecutionConfig, solve_roster_model
from app.solver.model_builder import ModelConfig, build_roster_model
from app.solver.persistence import persist_mapped_roster_run
from app.solver.pre_solver_validator import validate_scheduling_data
from app.solver.result_mapper import map_roster_result
from app.tests.test_roster_persistence import _build_persist_strict_fixture
from app.tests.test_roster_overrides_api import _build_override_fixture


def _build_primary_and_backup_dec2026_fixture():
    """Dec 2026 fixture requiring 2 staff on (B001, P001) so both E001 (PRIMARY) and E029 (BACKUP) are scheduled."""
    data = _build_override_fixture("STRICT")
    # Remove E001's B002 assignment so E001 holds B001 (PRIMARY) and E029 must cover B001 (BACKUP) and/or B002
    data.working_rules = {("B001", "P001"): data.working_rules[("B001", "P001")]}
    data.coverage_requirements = {
        ("B001", "P001"): [CoverageRequirementData("COV1", "B001", "P001", 2, 2, 3.0, 180, date(2026, 1, 1), None)]
    }
    data.absences = {}
    data.daily_coverage = {}
    data.operating_processes = {d: set() for d in data.dates}
    for d in data.dates:
        if d.weekday() in (4, 6) or d == date(2026, 12, 31):
            continue
        data.operating_processes[d].add(("B001", "P001"))
        data.daily_coverage[("B001", "P001", d)] = (2, 2, 3.0)

    data.assignments = [
        AssignmentData("A1", "E001", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True),
        AssignmentData("A4", "E029", "B001", "P001", "BACKUP", True, False, 1, date(2026, 1, 1), None, True),
    ]
    data.eligible_brand_processes = {
        "E001": {("B001", "P001")},
        "E029": {("B001", "P001")},
    }
    data.role_is_backup = {("E001", "B001", "P001"): False, ("E029", "B001", "P001"): True}
    data.daily_eligibility = {
        (emp_id, d): {("B001", "P001")}
        for emp_id in ("E001", "E029")
        for d in data.dates
    }
    return data


class TestAssignmentRolePersistenceAndHistory(unittest.TestCase):
    """Focused verification of assignment_role snapshot persistence, validation, and historical isolation."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        ops = cls.db.query(AppUser).filter(AppUser.username == "ops_manager").first()
        if ops is None:
            raise RuntimeError("Seeded ops_manager user missing.")
        cls.ops_user_id = ops.user_id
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

    def test_01_generated_primary_and_backup_persist_snapshots_and_resist_master_changes(self):
        fixture = _build_primary_and_backup_dec2026_fixture()
        quals = {"E001": {"P001"}, "E029": {"P001"}}

        with patch("app.solver.orchestrator.load_scheduling_data", return_value=fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value=quals,
        ):
            gen_resp = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "roster_name": "Role Snapshot Test", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
        self.assertEqual(gen_resp.status_code, 200, gen_resp.text)
        run_id = gen_resp.json()["roster_run_id"]
        self._created_run_ids.append(run_id)

        # Verify physical PostgreSQL `roster_assignments.assignment_role` values
        db_rows = (
            self.db.query(RosterAssignment)
            .filter(RosterAssignment.roster_run_id == run_id)
            .all()
        )
        self.assertGreater(len(db_rows), 0)
        e001_roles = {r.assignment_role for r in db_rows if r.employee_id == "E001"}
        e029_roles = {r.assignment_role for r in db_rows if r.employee_id == "E029"}
        self.assertEqual(e001_roles, {"PRIMARY"})
        self.assertEqual(e029_roles, {"BACKUP"})

        # Retrieval returns stored role_label, assignment_role, and role_source='SNAPSHOT'
        detail_before = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        e001_api_roles = {(a["role_label"], a["assignment_role"], a["is_backup"], a["role_source"]) for a in detail_before["assignments"] if a["employee_id"] == "E001"}
        e029_api_roles = {(a["role_label"], a["assignment_role"], a["is_backup"], a["role_source"]) for a in detail_before["assignments"] if a["employee_id"] == "E029"}
        self.assertEqual(e001_api_roles, {("PRIMARY", "PRIMARY", False, "SNAPSHOT")})
        self.assertEqual(e029_api_roles, {("BACKUP", "BACKUP", True, "SNAPSHOT")})

        # Now mutate master `employee_assignments` in PostgreSQL (flip E001 PRIMARY->BACKUP and deactivate E029 BACKUP)
        ea_e001 = self.db.query(EmployeeAssignment).filter(
            EmployeeAssignment.employee_id == "E001",
            EmployeeAssignment.brand_id == "B001",
            EmployeeAssignment.process_id == "P001",
        ).first()
        ea_e029 = self.db.query(EmployeeAssignment).filter(
            EmployeeAssignment.employee_id == "E029",
            EmployeeAssignment.brand_id == "B001",
            EmployeeAssignment.process_id == "P001",
        ).first()
        self.assertIsNotNone(ea_e001)
        self.assertIsNotNone(ea_e029)
        orig_e001_type = ea_e001.assignment_type
        orig_e029_active = ea_e029.is_active

        try:
            ea_e001.assignment_type = "BACKUP"
            ea_e029.is_active = False
            self.db.commit()

            # Historical retrieval MUST still report E001=PRIMARY and E029=BACKUP unchanged!
            detail_after = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
            e001_after = {(a["role_label"], a["assignment_role"], a["is_backup"], a["role_source"]) for a in detail_after["assignments"] if a["employee_id"] == "E001"}
            e029_after = {(a["role_label"], a["assignment_role"], a["is_backup"], a["role_source"]) for a in detail_after["assignments"] if a["employee_id"] == "E029"}
            self.assertEqual(e001_after, {("PRIMARY", "PRIMARY", False, "SNAPSHOT")})
            self.assertEqual(e029_after, {("BACKUP", "BACKUP", True, "SNAPSHOT")})
            self.assertEqual(
                detail_after["summary"]["primary_assignments"],
                detail_before["summary"]["primary_assignments"],
            )
            self.assertEqual(
                detail_after["summary"]["backup_assignments"],
                detail_before["summary"]["backup_assignments"],
            )
        finally:
            ea_e001.assignment_type = orig_e001_type
            ea_e029.is_active = orig_e029_active
            self.db.commit()

    def test_02_manual_override_persists_role_snapshots_preserves_untouched_and_matches_audit(self):
        fixture = _build_override_fixture("STRICT")
        quals = {"E001": {"P001"}, "E029": {"P001", "P002"}}

        with patch("app.solver.orchestrator.load_scheduling_data", return_value=fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value=quals,
        ):
            gen_resp = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "roster_name": "Override Role Snapshot", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
        self.assertEqual(gen_resp.status_code, 200, gen_resp.text)
        run_id = gen_resp.json()["roster_run_id"]
        self._created_run_ids.append(run_id)

        detail_before = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        e1_dec2_b1 = next(
            a for a in detail_before["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-02" and a["brand_id"] == "B001"
        )
        e29_dec2_sched = next(
            s for s in detail_before["day_schedules"] if s["employee_id"] == "E029" and s["work_date"] == "2026-12-02"
        )
        untouched_asg = next(
            a for a in detail_before["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-03" and a["brand_id"] == "B001"
        )

        # Assign E029 (BACKUP) on B001/P001 and remove E001 B001/P001 on Dec 2
        with patch("app.solver.override_service.load_scheduling_data", return_value=fixture), patch(
            "app.solver.override_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            r_edit = self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={
                    "edits": [
                        {
                            "edit_type": "DAY_STATUS",
                            "employee_id": "E029",
                            "work_date": "2026-12-02",
                            "day_schedule_id": e29_dec2_sched["day_schedule_id"],
                            "status": "WORK",
                            "shift_id": "SH001",
                            "assignments": [{"brand_id": "B001", "process_id": "P001", "role_label": "BACKUP"}],
                        },
                        {
                            "edit_type": "ASSIGNMENT",
                            "action": "REMOVE",
                            "employee_id": "E001",
                            "work_date": "2026-12-02",
                            "roster_assignment_id": e1_dec2_b1["roster_assignment_id"],
                        },
                    ]
                },
                headers=self.ops_headers,
            )
        self.assertEqual(r_edit.status_code, 200, r_edit.text)
        body = r_edit.json()

        self.db.expire_all()
        e29_db = self.db.query(RosterAssignment).filter(
            RosterAssignment.roster_run_id == run_id,
            RosterAssignment.employee_id == "E029",
            RosterAssignment.work_date == date(2026, 12, 2),
        ).one()
        self.assertEqual(e29_db.assignment_role, "BACKUP")

        # Audit log before_data / after_data captures consistent role_label snapshots
        logs = self.db.query(RosterChangeLog).filter(RosterChangeLog.roster_run_id == run_id).order_by(RosterChangeLog.change_log_id).all()
        self.assertEqual(logs[0].after_data["assignments"][0]["brand_id"], "B001")
        self.assertEqual(logs[1].before_data["role_label"], "PRIMARY")

        # Now REPLACE E029's B001->B002 (BACKUP) and ADD E001 B001 (PRIMARY)
        with patch("app.solver.override_service.load_scheduling_data", return_value=fixture), patch(
            "app.solver.override_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            r_replace = self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={
                    "edits": [
                        {
                            "edit_type": "ASSIGNMENT",
                            "action": "REPLACE",
                            "employee_id": "E029",
                            "work_date": "2026-12-02",
                            "roster_assignment_id": e29_db.roster_assignment_id,
                            "brand_id": "B002",
                            "process_id": "P001",
                            "role_label": "BACKUP",
                        },
                        {
                            "edit_type": "ASSIGNMENT",
                            "action": "ADD",
                            "employee_id": "E001",
                            "work_date": "2026-12-02",
                            "brand_id": "B001",
                            "process_id": "P001",
                            "role_label": "PRIMARY",
                        },
                    ]
                },
                headers=self.ops_headers,
            )
        self.assertEqual(r_replace.status_code, 200, r_replace.text)
        rep_body = r_replace.json()

        self.db.expire_all()
        untouched_db = self.db.get(RosterAssignment, untouched_asg["roster_assignment_id"])
        self.assertEqual(untouched_db.assignment_role, "PRIMARY")
        self.assertFalse(untouched_db.is_manual_override)

        e1_added = next(a for a in rep_body["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-02" and a["brand_id"] == "B001")
        self.assertEqual(e1_added["assignment_role"], "PRIMARY")
        self.assertEqual(e1_added["role_label"], "PRIMARY")

    def test_03_unsupported_roles_and_independent_validator_role_snapshot_checks(self):
        # 1. API schema rejects unsupported role_label values
        bad_api = self.client.put(
            "/api/v1/rosters/runs/1/overrides",
            json={
                "edits": [
                    {
                        "edit_type": "ASSIGNMENT",
                        "action": "ADD",
                        "employee_id": "E001",
                        "work_date": "2026-12-02",
                        "brand_id": "B001",
                        "process_id": "P001",
                        "role_label": "CONTRACTOR",
                    }
                ]
            },
            headers=self.ops_headers,
        )
        self.assertEqual(bad_api.status_code, 422)

        # 2. PostgreSQL CHECK constraint rejects unsupported assignment_role
        with self.assertRaises(IntegrityError):
            self.db.execute(
                text(
                    "INSERT INTO roster_assignments "
                    "(roster_run_id, employee_id, brand_id, process_id, work_date, shift_id, assignment_status, assignment_role, assigned_hours) "
                    "VALUES (999999, 'E001', 'B001', 'P001', '2026-12-02', 'SH001', 'WORK', 'CONTRACTOR', 3.00)"
                )
            )
        self.db.rollback()

        # 3. Independent validator refuses missing (None) or unsupported assignment_role snapshots
        data = _build_persist_strict_fixture()
        solve_res = solve_roster_model(
            build_roster_model(data, ModelConfig(mode="STRICT")),
            SolverExecutionConfig(max_time_in_seconds=10.0),
        )
        self.assertGreater(len(solve_res.assignments), 0)

        # Missing snapshot -> MISSING_ASSIGNMENT_ROLE_SNAPSHOT
        missing_role_solve = deepcopy(solve_res)
        missing_role_solve.assignments[0].assignment_role = None
        val_missing = validate_roster_solution(
            data, missing_role_solve, ModelConfig(mode="STRICT"), employee_qualifications={"E001": {"P001"}}
        )
        self.assertFalse(val_missing.is_valid)
        self.assertFalse(val_missing.is_publishable)
        self.assertIn("MISSING_ASSIGNMENT_ROLE_SNAPSHOT", val_missing.error_codes)

        # Unsupported string -> INVALID_ASSIGNMENT_ROLE
        invalid_role_solve = deepcopy(solve_res)
        invalid_role_solve.assignments[0].assignment_role = "CONTRACTOR"
        val_invalid = validate_roster_solution(
            data, invalid_role_solve, ModelConfig(mode="STRICT"), employee_qualifications={"E001": {"P001"}}
        )
        self.assertFalse(val_invalid.is_valid)
        self.assertFalse(val_invalid.is_publishable)
        self.assertIn("INVALID_ASSIGNMENT_ROLE", val_invalid.error_codes)

    def test_04_legacy_records_without_role_snapshot_handled_safely_without_primary_assumption(self):
        fixture = _build_primary_and_backup_dec2026_fixture()
        quals = {"E001": {"P001"}, "E029": {"P001"}}
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value=quals,
        ):
            gen_resp = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "roster_name": "Legacy Null Role Test", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
        self.assertEqual(gen_resp.status_code, 200)
        run_id = gen_resp.json()["roster_run_id"]
        self._created_run_ids.append(run_id)

        # Simulate legacy row for E029 (which would have been wrong or missing) by nulling assignment_role
        self.db.execute(
            text("UPDATE roster_assignments SET assignment_role = NULL WHERE roster_run_id = :rid AND employee_id = 'E029'"),
            {"rid": run_id},
        )
        self.db.commit()

        detail = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        self.assertFalse(detail["is_valid"])
        self.assertFalse(detail["is_publishable"])
        self.assertEqual(detail["validation_status"], "FAILED")
        self.assertIsNotNone(detail["metadata_warning"])
        self.assertIn("UNKNOWN", detail["metadata_warning"])

        e29_rows = [a for a in detail["assignments"] if a["employee_id"] == "E029"]
        self.assertTrue(all(a["assignment_role"] is None for a in e29_rows))
        self.assertTrue(all(a["role_label"] == "UNKNOWN" for a in e29_rows))
        self.assertTrue(all(a["role_source"] == "LEGACY_UNRECORDED" for a in e29_rows))
        # Missing legacy roles must NOT be counted under primary_assignments or backup_assignments
        e001_count = sum(1 for a in detail["assignments"] if a["employee_id"] == "E001")
        self.assertEqual(detail["summary"]["primary_assignments"], e001_count)
        self.assertEqual(detail["summary"]["backup_assignments"], 0)

    def test_05_persistence_rollback_on_invalid_role_snapshot(self):
        runs_before = self.db.execute(text("SELECT COUNT(*) FROM roster_runs")).scalar()
        sched_before = self.db.execute(text("SELECT COUNT(*) FROM roster_day_schedules")).scalar()
        asg_before = self.db.execute(text("SELECT COUNT(*) FROM roster_assignments")).scalar()

        data = _build_persist_strict_fixture()
        cfg = ModelConfig(mode="STRICT")
        pre_res = validate_scheduling_data(data)
        solve_res = solve_roster_model(build_roster_model(data, cfg), SolverExecutionConfig(max_time_in_seconds=10.0))
        self.assertGreater(len(solve_res.assignments), 0)
        val_res = validate_roster_solution(data, solve_res, cfg, employee_qualifications={"E001": {"P001"}})
        mapped = map_roster_result(data, solve_res, val_res, pre_res)

        # Corrupt assignment role_label to an unsupported value -> triggers PG CHECK constraint IntegrityError
        bad_mapped = deepcopy(mapped)
        bad_mapped.assignments[0].role_label = "UNSUPPORTED_ROLE"

        with self.assertRaises(IntegrityError):
            persist_mapped_roster_run(
                self.db,
                bad_mapped,
                roster_name="Role Rollback Test",
                created_by_user_id=self.ops_user_id,
            )

        self.assertEqual(self.db.execute(text("SELECT COUNT(*) FROM roster_runs")).scalar(), runs_before)
        self.assertEqual(self.db.execute(text("SELECT COUNT(*) FROM roster_day_schedules")).scalar(), sched_before)
        self.assertEqual(self.db.execute(text("SELECT COUNT(*) FROM roster_assignments")).scalar(), asg_before)


if __name__ == "__main__":
    unittest.main()
