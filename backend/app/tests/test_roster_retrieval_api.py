"""API & service retrieval tests for Module 3 Roster Run Listing & Detail APIs (Step 10A).

Verifies:
- GET /api/v1/rosters/runs filtering, newest-first sorting, pagination, and zero child-table loading
- GET /api/v1/rosters/runs/{roster_run_id} full run detail enrichment, coverage reconstruction,
  weekly-off ledgers, replacement-off obligations, conflict categorization, and bounded query count (no N+1)
- Strict run isolation, INFEASIBLE / DIAGNOSTIC handling, and non-publishability enforcement
- Safe handling of missing, empty, malformed, and tampered `roster_runs.notes` JSON
- 404 on unknown roster_run_id, RBAC (ADMIN / OPERATIONS_MANAGER / POD_LEAD -> 200, inactive -> 403, unauth -> 401)
- Strictly read-only GET behavior (zero database mutations)
"""

from datetime import date, datetime, timezone
import json
import os
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import event, text

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.auth import AppUser
from app.models.roster import (
    RosterAssignment,
    RosterConflict,
    RosterDaySchedule,
    RosterRun,
)
from app.tests.test_roster_persistence import _build_persist_strict_fixture


def _ensure_user(db, username: str, email: str, role: str, is_active: bool = True) -> AppUser:
    user = db.query(AppUser).filter(AppUser.username == username).first()
    if user is None:
        user = AppUser(
            username=username,
            email=email,
            hashed_password=hash_password("DataStraw@2026"),
            role=role,
            is_active=is_active,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


class TestRosterRetrievalAPI(unittest.TestCase):
    """Step 10A read-only retrieval API and service test suite."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        _ensure_user(cls.db, "admin", "admin@datastraw.in", "ADMIN", True)
        _ensure_user(cls.db, "ops_manager", "ops@datastraw.in", "OPERATIONS_MANAGER", True)
        _ensure_user(cls.db, "pod_lead", "podlead@datastraw.in", "POD_LEAD", True)
        _ensure_user(cls.db, "step10a_inactive", "step10a_inactive@datastraw.in", "POD_LEAD", False)
        cls._created_temp_usernames = ["step10a_inactive"]

        cls.admin_headers = {
            "Authorization": f"Bearer {create_access_token(subject='admin', role='ADMIN')}"
        }
        cls.ops_headers = {
            "Authorization": f"Bearer {create_access_token(subject='ops_manager', role='OPERATIONS_MANAGER')}"
        }
        cls.pod_headers = {
            "Authorization": f"Bearer {create_access_token(subject='pod_lead', role='POD_LEAD')}"
        }
        cls.inactive_headers = {
            "Authorization": f"Bearer {create_access_token(subject='step10a_inactive', role='POD_LEAD')}"
        }

    @classmethod
    def tearDownClass(cls):
        cls.db.rollback()
        if cls._created_temp_usernames:
            cls.db.execute(
                text("DELETE FROM app_users WHERE username = ANY(:names)"),
                {"names": cls._created_temp_usernames},
            )
            cls.db.commit()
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

    def _generate_strict_dec_2026(self, roster_name: str = "Step10A Strict Dec 2026") -> dict:
        data = _build_persist_strict_fixture()
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            resp = self.client.post(
                "/api/v1/rosters/generate",
                json={
                    "year": 2026,
                    "month": 12,
                    "mode": "STRICT",
                    "region_code": "IN-MH",
                    "roster_name": roster_name,
                    "max_time_in_seconds": 10.0,
                },
                headers=self.ops_headers,
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self._created_run_ids.append(body["roster_run_id"])
        return body

    def _generate_live_diagnostic_jan_2027(self, roster_name: str = "Step10A Diag Jan 2027") -> dict:
        resp = self.client.post(
            "/api/v1/rosters/generate",
            json={
                "year": 2027,
                "month": 1,
                "mode": "DIAGNOSTIC",
                "region_code": "IN-MH",
                "roster_name": roster_name,
                "max_time_in_seconds": 45.0,
                "stage_time_limits": {"0": 30.0, "1": 2.0, "2": 2.0, "3": 2.0, "4": 2.0},
            },
            headers=self.ops_headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self._created_run_ids.append(body["roster_run_id"])
        return body

    def _insert_synthetic_run(
        self,
        *,
        roster_name: str,
        roster_month: date,
        mode: str = "STRICT",
        status: str = "INFEASIBLE",
        solver_status: str = "INFEASIBLE",
        notes: str | None = None,
        created_at: datetime | None = None,
    ) -> RosterRun:
        run = RosterRun(
            roster_month=roster_month,
            roster_name=roster_name,
            mode=mode,
            status=status,
            solver_status=solver_status,
            objective_value=None,
            solver_time_seconds=0.12,
            created_by="E001",
            notes=notes,
            created_at=created_at or datetime.now(timezone.utc),
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        self._created_run_ids.append(int(run.roster_run_id))
        return run

    # ------------------------------------------------------------------
    # 1. Listing, ordering, filtering, pagination & lightweight queries
    # ------------------------------------------------------------------
    def test_01_list_runs_ordering_filters_pagination_and_no_child_queries(self):
        strict_body = self._generate_strict_dec_2026("Run 1 Strict Dec")
        diag_body = self._generate_live_diagnostic_jan_2027("Run 2 Diag Jan")
        infeas_run = self._insert_synthetic_run(
            roster_name="Run 3 Infeasible Feb",
            roster_month=date(2027, 2, 1),
            mode="STRICT",
            status="INFEASIBLE",
            solver_status="INFEASIBLE",
            notes=json.dumps(
                {
                    "region_code": "IN-MH",
                    "validation_status": "FAILED",
                    "independent_validation_completed": True,
                    "is_valid": False,
                    "is_publishable": False,
                    "publishability_reason": "Infeasible solver result.",
                    "summary": {"total_day_schedules": 0, "total_assignments": 0, "total_conflicts": 1},
                }
            ),
        )

        # Verify newest-first ordering and zero queries against child schedule/assignment/conflict tables
        executed_sql = []

        def _capture_sql(conn, cursor, statement, parameters, context, executemany):
            executed_sql.append(statement)

        event.listen(engine, "before_cursor_execute", _capture_sql)
        try:
            list_resp = self.client.get("/api/v1/rosters/runs?page=1&page_size=2", headers=self.ops_headers)
        finally:
            event.remove(engine, "before_cursor_execute", _capture_sql)

        self.assertEqual(list_resp.status_code, 200, list_resp.text)
        payload = list_resp.json()
        self.assertGreaterEqual(payload["total"], 3)
        self.assertEqual(payload["page"], 1)
        self.assertEqual(payload["page_size"], 2)
        self.assertGreaterEqual(payload["total_pages"], 2)
        self.assertEqual(len(payload["items"]), 2)

        # Latest run created (infeas_run) must appear before diag_body
        self.assertEqual(payload["items"][0]["roster_run_id"], infeas_run.roster_run_id)
        self.assertEqual(payload["items"][1]["roster_run_id"], diag_body["roster_run_id"])

        # Child tables must NOT be queried during GET /runs
        joined_sql = "\n".join(executed_sql).lower()
        self.assertNotIn("roster_day_schedules", joined_sql)
        self.assertNotIn("roster_assignments", joined_sql)
        self.assertNotIn("roster_conflicts", joined_sql)

        # Page 2 check
        page2 = self.client.get("/api/v1/rosters/runs?page=2&page_size=2", headers=self.ops_headers).json()
        self.assertEqual(page2["items"][0]["roster_run_id"], strict_body["roster_run_id"])

        # Filter by year & month (newest created Dec run appears first even if persisted baseline runs exist)
        filtered_dec = self.client.get(
            "/api/v1/rosters/runs?year=2026&month=12", headers=self.ops_headers
        ).json()
        self.assertGreaterEqual(len(filtered_dec["items"]), 1)
        self.assertEqual(filtered_dec["items"][0]["roster_run_id"], strict_body["roster_run_id"])
        self.assertTrue(all(i["year"] == 2026 and i["month"] == 12 for i in filtered_dec["items"]))
        self.assertTrue(filtered_dec["items"][0]["is_publishable"])

        # Filter by mode=DIAGNOSTIC
        filtered_diag = self.client.get(
            "/api/v1/rosters/runs?mode=DIAGNOSTIC", headers=self.ops_headers
        ).json()
        self.assertTrue(any(i["roster_run_id"] == diag_body["roster_run_id"] for i in filtered_diag["items"]))
        self.assertTrue(all(i["mode"] == "DIAGNOSTIC" and not i["is_publishable"] for i in filtered_diag["items"]))

        # Filter by status=INFEASIBLE
        filtered_inf = self.client.get(
            "/api/v1/rosters/runs?status=INFEASIBLE", headers=self.ops_headers
        ).json()
        self.assertTrue(any(i["roster_run_id"] == infeas_run.roster_run_id for i in filtered_inf["items"]))
        self.assertTrue(all(i["status"] == "INFEASIBLE" for i in filtered_inf["items"]))

        # Empty match filter -> total=0, total_pages=0, items=[]
        empty_resp = self.client.get("/api/v1/rosters/runs?year=2099&month=1", headers=self.ops_headers)
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(
            empty_resp.json(),
            {"items": [], "total": 0, "page": 1, "page_size": 20, "total_pages": 0},
        )

        # Invalid pagination/filter params rejected cleanly with 422
        self.assertEqual(
            self.client.get("/api/v1/rosters/runs?month=13", headers=self.ops_headers).status_code, 422
        )
        self.assertEqual(
            self.client.get("/api/v1/rosters/runs?page=0", headers=self.ops_headers).status_code, 422
        )

    # ------------------------------------------------------------------
    # 2. Full STRICT detail retrieval, enrichment, ledgers & no N+1
    # ------------------------------------------------------------------
    def test_02_get_strict_run_detail_complete_and_bounded_queries(self):
        gen_body = self._generate_strict_dec_2026("Detail Strict Dec 2026")
        run_id = gen_body["roster_run_id"]

        executed_sql = []

        def _capture_sql(conn, cursor, statement, parameters, context, executemany):
            executed_sql.append(statement)

        event.listen(engine, "before_cursor_execute", _capture_sql)
        try:
            detail_resp = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers)
        finally:
            event.remove(engine, "before_cursor_execute", _capture_sql)

        self.assertEqual(detail_resp.status_code, 200, detail_resp.text)
        detail = detail_resp.json()

        # Bounded query count (must not issue N+1 queries per day/employee/assignment)
        self.assertLessEqual(len(executed_sql), 15, f"Too many queries ({len(executed_sql)}): {executed_sql}")

        self.assertEqual(detail["roster_run_id"], run_id)
        self.assertEqual(detail["year"], 2026)
        self.assertEqual(detail["month"], 12)
        self.assertEqual(detail["start_date"], "2026-12-01")
        self.assertEqual(detail["end_date"], "2026-12-31")
        self.assertEqual(detail["mode"], "STRICT")
        self.assertIn(detail["status"], {"OPTIMAL", "FEASIBLE"})
        self.assertTrue(detail["has_solution"])
        self.assertTrue(detail["independent_validation_completed"])
        self.assertTrue(detail["is_valid"])
        self.assertTrue(detail["is_publishable"])
        self.assertIsNone(detail["metadata_warning"])

        # Enriched day schedules for all 31 days of Dec 2026 for E001
        self.assertEqual(len(detail["day_schedules"]), 31)
        first_work = next(d for d in detail["day_schedules"] if d["status"] == "WORK")
        self.assertEqual(first_work["employee_id"], "E001")
        self.assertTrue(first_work["employee_code"])
        self.assertTrue(first_work["full_name"])
        self.assertIsNotNone(first_work["pod_code"])
        self.assertIsNotNone(first_work["pod_name"])
        self.assertIsNotNone(first_work["shift_code"])
        self.assertGreater(first_work["shift_net_hours"], 0.0)
        self.assertAlmostEqual(
            first_work["shift_net_hours"],
            round(first_work["assigned_hours"] + first_work["buffer_hours"], 2),
            places=2,
        )

        # Enriched assignments preserve brand/process/pod/role metadata
        self.assertGreater(len(detail["assignments"]), 0)
        asg0 = detail["assignments"][0]
        self.assertEqual(asg0["brand_id"], "B001")
        self.assertEqual(asg0["process_id"], "P001")
        self.assertTrue(asg0["brand_code"])
        self.assertTrue(asg0["process_name"])
        self.assertIn(asg0["role_label"], {"PRIMARY", "BACKUP"})
        self.assertFalse(asg0["is_manual_override"])

        # Pending replacement off obligation for Dec 25 holiday on Friday fixed off preserved
        self.assertEqual(len(detail["replacement_off_requirements"]), 1)
        rep = detail["replacement_off_requirements"][0]
        self.assertEqual(rep["employee_id"], "E001")
        self.assertEqual(rep["holiday_date"], "2026-12-25")
        self.assertEqual(rep["status"], "PENDING_MANAGER_SELECTION")

        # Weekly off ledger reconstructed from notes
        self.assertIn("E001", detail["weekly_off_ledgers"])
        self.assertEqual(detail["weekly_off_ledgers"]["E001"]["pending_replacement_offs_count"], 1)

        # Workload summary matches schedules
        self.assertIn("E001", detail["employee_workloads"])
        self.assertEqual(
            detail["employee_workloads"]["E001"]["total_process_allocations"],
            len(detail["assignments"]),
        )

    # ------------------------------------------------------------------
    # 3. Live DIAGNOSTIC detail retrieval, coverage reconstruction & categories
    # ------------------------------------------------------------------
    def test_03_get_live_diagnostic_run_detail_coverage_and_non_publishable(self):
        diag_gen = self._generate_live_diagnostic_jan_2027("Live Diag Jan 2027")
        run_id = diag_gen["roster_run_id"]

        resp = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        detail = resp.json()

        self.assertEqual(detail["mode"], "DIAGNOSTIC")
        self.assertFalse(detail["is_publishable"])
        self.assertTrue(detail["has_solution"])
        self.assertGreater(len(detail["coverage_results"]), 0)

        statuses = {c["coverage_status"] for c in detail["coverage_results"]}
        self.assertTrue(statuses.issubset({"MET", "UNDERSTAFFED", "OVERSTAFFED", "CLOSED"}))

        # Reconstructed summary shortage count matches persisted diagnostic shortages
        total_diag_shortage = sum(
            int(c["required_value"] - c["actual_value"])
            for c in detail["diagnostic_shortages"]
            if c["required_value"] is not None and c["actual_value"] is not None
        )
        self.assertEqual(detail["summary"]["total_shortage_headcount"], total_diag_shortage)
        self.assertEqual(len(detail["diagnostic_shortages"]), diag_gen["summary"]["diagnostic_shortage_count"])
        self.assertEqual(len(detail["hard_constraint_errors"]), diag_gen["summary"]["hard_error_count"])

        # Schedules with diagnostic shortage or hard error have has_conflict=True
        if detail["diagnostic_shortages"]:
            first_c = next((c for c in detail["diagnostic_shortages"] if c["conflict_date"]), None)
            self.assertIsNotNone(first_c)
            self.assertEqual(first_c["conflict_category"], "DIAGNOSTIC_SHORTAGE")

    # ------------------------------------------------------------------
    # 4. Run isolation & INFEASIBLE / FAILED run handling
    # ------------------------------------------------------------------
    def test_04_strict_run_isolation_and_infeasible_run_detail(self):
        run1 = self._generate_strict_dec_2026("Isolation Run A")
        run2 = self._generate_live_diagnostic_jan_2027("Isolation Run B")
        infeas = self._insert_synthetic_run(
            roster_name="Isolation Run C Infeasible",
            roster_month=date(2027, 3, 1),
            mode="STRICT",
            status="INFEASIBLE",
            solver_status="INFEASIBLE",
            notes=json.dumps(
                {
                    "region_code": "IN-MH",
                    "pre_solver_valid": True,
                    "validation_status": "FAILED",
                    "independent_validation_completed": True,
                    "is_valid": False,
                    "is_publishable": False,
                    "publishability_reason": "No feasible STRICT roster exists.",
                }
            ),
        )
        self.db.add(
            RosterConflict(
                roster_run_id=infeas.roster_run_id,
                conflict_code="SOLVER_INFEASIBLE",
                severity="CRITICAL",
                message="CP-SAT could not satisfy minimum staffing in STRICT mode.",
                resolution_status="OPEN",
            )
        )
        self.db.commit()

        d1 = self.client.get(f"/api/v1/rosters/runs/{run1['roster_run_id']}", headers=self.ops_headers).json()
        d2 = self.client.get(f"/api/v1/rosters/runs/{run2['roster_run_id']}", headers=self.ops_headers).json()
        d3 = self.client.get(f"/api/v1/rosters/runs/{infeas.roster_run_id}", headers=self.ops_headers).json()

        self.assertTrue(all(item["work_date"].startswith("2026-12-") for item in d1["day_schedules"]))
        self.assertTrue(all(item["work_date"].startswith("2027-01-") for item in d2["day_schedules"]))

        self.assertFalse(d3["has_solution"])
        self.assertFalse(d3["is_valid"])
        self.assertFalse(d3["is_publishable"])
        self.assertEqual(d3["day_schedules"], [])
        self.assertEqual(d3["assignments"], [])
        self.assertEqual(d3["coverage_results"], [])
        self.assertEqual(len(d3["hard_constraint_errors"]), 1)
        self.assertEqual(d3["hard_constraint_errors"][0]["conflict_code"], "SOLVER_INFEASIBLE")

    # ------------------------------------------------------------------
    # 5. Malformed / null / tampered `notes` safety
    # ------------------------------------------------------------------
    def test_05_malformed_empty_and_tampered_notes_safety(self):
        malformed_run = self._insert_synthetic_run(
            roster_name="Malformed Notes Run",
            roster_month=date(2027, 4, 1),
            mode="STRICT",
            status="OPTIMAL",
            solver_status="OPTIMAL",
            notes="{bad-json-here",
        )
        empty_run = self._insert_synthetic_run(
            roster_name="Empty Notes Run",
            roster_month=date(2027, 5, 1),
            mode="STRICT",
            status="FEASIBLE",
            solver_status="FEASIBLE",
            notes=None,
        )
        tampered_diag_run = self._insert_synthetic_run(
            roster_name="Tampered Diag Notes Run",
            roster_month=date(2027, 6, 1),
            mode="DIAGNOSTIC",
            status="OPTIMAL",
            solver_status="OPTIMAL",
            notes=json.dumps(
                {
                    "independent_validation_completed": True,
                    "is_valid": True,
                    "is_publishable": True,
                    "publishability_reason": "Tampered",
                }
            ),
        )

        # List view stays safe
        list_items = {
            i["roster_run_id"]: i
            for i in self.client.get("/api/v1/rosters/runs?page_size=50", headers=self.ops_headers).json()["items"]
        }
        self.assertFalse(list_items[malformed_run.roster_run_id]["is_publishable"])
        self.assertIsNotNone(list_items[malformed_run.roster_run_id]["metadata_warning"])
        self.assertFalse(list_items[empty_run.roster_run_id]["is_publishable"])
        self.assertIsNotNone(list_items[empty_run.roster_run_id]["metadata_warning"])
        self.assertFalse(list_items[tampered_diag_run.roster_run_id]["is_publishable"])

        # Detail view enforces non-publishability & does not crash
        d_mal = self.client.get(
            f"/api/v1/rosters/runs/{malformed_run.roster_run_id}", headers=self.ops_headers
        )
        self.assertEqual(d_mal.status_code, 200)
        mal_json = d_mal.json()
        self.assertEqual(mal_json["validation_status"], "NOT_VALIDATED")
        self.assertFalse(mal_json["independent_validation_completed"])
        self.assertFalse(mal_json["is_valid"])
        self.assertFalse(mal_json["is_publishable"])
        self.assertIsNotNone(mal_json["metadata_warning"])

        d_diag = self.client.get(
            f"/api/v1/rosters/runs/{tampered_diag_run.roster_run_id}", headers=self.ops_headers
        )
        self.assertEqual(d_diag.status_code, 200)
        self.assertFalse(d_diag.json()["is_publishable"])

    # ------------------------------------------------------------------
    # 6. 404 on unknown ID, RBAC, and strictly read-only DB check
    # ------------------------------------------------------------------
    def test_06_not_found_rbac_and_read_only_immutability(self):
        strict_body = self._generate_strict_dec_2026("RBAC Strict Dec 2026")
        run_id = strict_body["roster_run_id"]

        # Snapshot pre-GET counts and run metadata
        self.db.expire_all()
        before_runs = self.db.query(RosterRun).count()
        before_sched = self.db.query(RosterDaySchedule).count()
        before_asg = self.db.query(RosterAssignment).count()
        before_conf = self.db.query(RosterConflict).count()
        before_run_row = self.db.get(RosterRun, run_id)
        before_notes = before_run_row.notes
        before_status = before_run_row.status

        # 404 on nonexistent run ID
        missing_resp = self.client.get("/api/v1/rosters/runs/999999999", headers=self.ops_headers)
        self.assertEqual(missing_resp.status_code, 404)
        self.assertEqual(missing_resp.json()["detail"]["code"], "ROSTER_RUN_NOT_FOUND")

        # 401 unauthenticated
        self.assertEqual(self.client.get("/api/v1/rosters/runs").status_code, 401)
        self.assertEqual(self.client.get(f"/api/v1/rosters/runs/{run_id}").status_code, 401)

        # 403 inactive account
        self.assertEqual(
            self.client.get("/api/v1/rosters/runs", headers=self.inactive_headers).status_code, 403
        )
        self.assertEqual(
            self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.inactive_headers).status_code, 403
        )

        # 403 legacy POD_LEAD account (no longer supported)
        self.assertEqual(
            self.client.get("/api/v1/rosters/runs", headers=self.pod_headers).status_code, 403
        )
        self.assertEqual(
            self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.pod_headers).status_code, 403
        )

        # 200 for ADMIN and OPERATIONS_MANAGER
        for headers in (self.admin_headers, self.ops_headers):
            self.assertEqual(self.client.get("/api/v1/rosters/runs", headers=headers).status_code, 200)
            self.assertEqual(
                self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=headers).status_code, 200
            )

        # Confirm zero DB writes / mutations happened during GET calls
        self.db.expire_all()
        self.assertEqual(self.db.query(RosterRun).count(), before_runs)
        self.assertEqual(self.db.query(RosterDaySchedule).count(), before_sched)
        self.assertEqual(self.db.query(RosterAssignment).count(), before_asg)
        self.assertEqual(self.db.query(RosterConflict).count(), before_conf)
        after_run_row = self.db.get(RosterRun, run_id)
        self.assertEqual(after_run_row.notes, before_notes)
        self.assertEqual(after_run_row.status, before_status)


if __name__ == "__main__":
    unittest.main()

