"""API integration tests for Module 3 Roster Generation Endpoint (Step 8).

Covers POST /api/v1/rosters/generate across:
- Authentication (401) & RBAC (403 for POD_LEAD, 200 for OPERATIONS_MANAGER/ADMIN)
- Invalid JSON input validation (422)
- End-to-end STRICT generation (JSON structure, ledgers, schedules, workloads, publishability)
- Live PostgreSQL Dec 2026 STRICT INFEASIBLE and DIAGNOSTIC generation (no DB persistence)
- Zero-shortage DIAGNOSTIC non-publishability
- Pre-solver validation blocking error (422) & post-solve independent validation failure (200 FAILED)
- Unexpected exception handling (500)
"""

from datetime import date
import os
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.main import app
from app.models.auth import AppUser
from app.solver.data_loader import AbsenceRecord, PublicHolidayData, WeeklyOffPolicyData, WorkingRuleData
from app.tests.test_pre_solver_validator import build_valid_fixture


def _build_api_strict_fixture():
    """Build a valid self-consistent Dec 2026 fixture for API pipeline tests."""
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


class TestRosterGenerationAPI(unittest.TestCase):
    """Step 8 API workflow integration tests."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        for u_name, u_email, u_role in [
            ("admin", "admin@datastraw.in", "ADMIN"),
            ("ops_manager", "ops@datastraw.in", "OPERATIONS_MANAGER"),
            ("pod_lead", "podlead@datastraw.in", "POD_LEAD"),
        ]:
            u = cls.db.query(AppUser).filter(AppUser.username == u_name).first()
            if not u:
                cls.db.add(
                    AppUser(
                        username=u_name,
                        email=u_email,
                        hashed_password=hash_password("DataStraw@2026"),
                        role=u_role,
                        is_active=True,
                    )
                )
                cls.db.commit()

        cls.ops_headers = {
            "Authorization": f"Bearer {create_access_token(subject='ops_manager', role='OPERATIONS_MANAGER')}"
        }
        cls.pod_lead_headers = {
            "Authorization": f"Bearer {create_access_token(subject='pod_lead', role='POD_LEAD')}"
        }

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

    def test_01_auth_rbac_and_invalid_input_validation(self):
        """Enforce 401 unauthenticated, 403 for POD_LEAD, and 422 for malformed request parameters."""
        ep = "/api/v1/rosters/generate"
        # Unauthenticated -> 401
        res_anon = self.client.post(ep, json={"year": 2026, "month": 12, "mode": "STRICT"})
        self.assertEqual(res_anon.status_code, 401)

        # POD_LEAD -> 403
        res_pod = self.client.post(
            ep, json={"year": 2026, "month": 12, "mode": "STRICT"}, headers=self.pod_lead_headers
        )
        self.assertEqual(res_pod.status_code, 403)

        # Invalid payloads -> 422
        for bad_payload in [
            {"year": 2026, "month": 13, "mode": "STRICT"},
            {"year": 2026, "month": 12, "mode": "INVALID_MODE"},
            {"year": 2026, "month": 12, "mode": "STRICT", "max_time_in_seconds": -5},
            {"year": 2026, "month": 12, "mode": "STRICT", "stage_time_limits": {"9": 2.0}},
        ]:
            res_bad = self.client.post(ep, json=bad_payload, headers=self.ops_headers)
            self.assertEqual(res_bad.status_code, 422, f"Expected 422 for payload {bad_payload}")

    def test_02_successful_strict_generation_full_pipeline(self):
        """Run full Steps 3-7 pipeline through API for a feasible STRICT fixture and verify JSON schema + zero DB writes."""
        fixture = _build_api_strict_fixture()

        with patch("app.solver.orchestrator.load_scheduling_data", return_value=fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            res = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn("roster_run_id", body)
        self._created_run_ids.append(body["roster_run_id"])
        self.assertTrue(body["persisted"])
        self.assertIsNone(body["published_at"])
        self.assertEqual(body["year"], 2026)
        self.assertEqual(body["month"], 12)
        self.assertEqual(body["mode"], "STRICT")
        self.assertTrue(body["pre_solver_valid"])
        self.assertEqual(body["solver_status"], "OPTIMAL")
        self.assertTrue(body["solver_feasible"])
        self.assertTrue(body["solver_optimal"])
        self.assertEqual(body["validation_status"], "PASSED")
        self.assertTrue(body["independent_validation_completed"])
        self.assertTrue(body["is_valid"])
        self.assertTrue(body["is_publishable"])
        self.assertEqual(body["recommended_run_status"], "OPTIMAL")

        self.assertEqual(len(body["day_schedules"]), 31)
        self.assertGreater(len(body["assignments"]), 0)
        self.assertEqual(len(body["coverage_results"]), 31)
        self.assertIn("E001", body["employee_workloads"])
        self.assertIn("E001", body["weekly_off_ledgers"])
        self.assertEqual(len(body["replacement_off_requirements"]), 1)
        self.assertEqual(body["replacement_off_requirements"][0]["status"], "PENDING_MANAGER_SELECTION")
        self.assertFalse(body["replacement_off_requirements"][0]["auto_approved_comp_off"])
        self.assertEqual(body["hard_constraint_errors"], [])
        self.assertEqual(body["diagnostic_shortages"], [])

        # Verify Step 9 persisted exact run and child rows without auto-publishing
        run_id = body["roster_run_id"]
        sched_cnt = self.db.execute(
            text("SELECT COUNT(*) FROM roster_day_schedules WHERE roster_run_id = :rid"),
            {"rid": run_id},
        ).scalar()
        asg_cnt = self.db.execute(
            text("SELECT COUNT(*) FROM roster_assignments WHERE roster_run_id = :rid"),
            {"rid": run_id},
        ).scalar()
        self.assertEqual(sched_cnt, 31)
        self.assertEqual(asg_cnt, len(body["assignments"]))

    def test_03_live_db_strict_infeasible_and_diagnostic_mode(self):
        """Run API against live PostgreSQL Dec 2026 (STRICT & DIAGNOSTIC) and understaffed INFEASIBLE fixture."""
        # 1. Live DB STRICT -> FEASIBLE & publishable cleanly via API
        res_strict = self.client.post(
            "/api/v1/rosters/generate",
            json={
                "year": 2026,
                "month": 12,
                "mode": "STRICT",
                "max_brands_per_employee_per_day": 2,
                "max_time_in_seconds": 25.0,
                "stage_time_limits": {"1": 10.0, "2": 10.0, "3": 3.0, "4": 2.0},
            },
            headers=self.ops_headers,
        )
        self.assertEqual(res_strict.status_code, 200)
        b_strict = res_strict.json()
        self._created_run_ids.append(b_strict["roster_run_id"])
        self.assertIn(b_strict["solver_status"], ("OPTIMAL", "FEASIBLE"))
        self.assertIn(b_strict["recommended_run_status"], ("OPTIMAL", "FEASIBLE"))
        self.assertTrue(b_strict["is_valid"])
        self.assertTrue(b_strict["is_publishable"])
        self.assertEqual(len(b_strict["day_schedules"]), 30 * 31)
        self.assertEqual(b_strict["hard_constraint_errors"], [])
        self.assertEqual(b_strict["diagnostic_shortages"], [])

        # 2. Live DB DIAGNOSTIC -> 930 day schedules, zero shortages, still non-publishable
        res_diag = self.client.post(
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
        self.assertEqual(res_diag.status_code, 200)
        b_diag = res_diag.json()
        self._created_run_ids.append(b_diag["roster_run_id"])
        self.assertEqual(b_diag["mode"], "DIAGNOSTIC")
        self.assertIn(b_diag["solver_status"], ("OPTIMAL", "FEASIBLE"))
        self.assertFalse(b_diag["is_publishable"])
        self.assertEqual(len(b_diag["day_schedules"]), 30 * 31)
        self.assertEqual(len(b_diag["employee_workloads"]), 30)
        self.assertEqual(b_diag["diagnostic_shortages"], [])
        self.assertEqual(b_diag["hard_constraint_errors"], [])

        # 3. Understaffed fixture -> STRICT INFEASIBLE & DIAGNOSTIC shortages cleanly mapped
        short_fixture = _build_api_strict_fixture()
        short_fixture.coverage_requirements[("B001", "P001")][0].minimum_staff = 2
        short_fixture.coverage_requirements[("B001", "P001")][0].maximum_staff = 2
        for d in short_fixture.dates:
            if ("B001", "P001") in short_fixture.operating_processes.get(d, set()):
                short_fixture.daily_coverage[("B001", "P001", d)] = (2, 2, 3.0)

        with patch("app.solver.orchestrator.load_scheduling_data", return_value=short_fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            res_inf = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
            self.assertEqual(res_inf.status_code, 200)
            b_inf = res_inf.json()
            self._created_run_ids.append(b_inf["roster_run_id"])
            self.assertEqual(b_inf["solver_status"], "INFEASIBLE")
            self.assertEqual(b_inf["validation_status"], "FAILED")
            self.assertFalse(b_inf["is_valid"])
            self.assertFalse(b_inf["is_publishable"])
            self.assertEqual(b_inf["day_schedules"], [])

            res_short_diag = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "DIAGNOSTIC", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
            self.assertEqual(res_short_diag.status_code, 200)
            b_short_diag = res_short_diag.json()
            self._created_run_ids.append(b_short_diag["roster_run_id"])
            self.assertFalse(b_short_diag["is_publishable"])
            self.assertGreater(len(b_short_diag["diagnostic_shortages"]), 0)

        # Zero-shortage DIAGNOSTIC must also stay non-publishable
        zero_fixture = _build_api_strict_fixture()
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=zero_fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            res_zero_diag = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "DIAGNOSTIC", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
        self.assertEqual(res_zero_diag.status_code, 200)
        b_zd = res_zero_diag.json()
        self._created_run_ids.append(b_zd["roster_run_id"])
        self.assertTrue(b_zd["is_valid"])
        self.assertFalse(b_zd["is_publishable"])
        self.assertEqual(b_zd["validation_status"], "PASSED_WITH_WARNINGS")

    def test_04_pre_solver_blocking_post_solve_failure_and_internal_error(self):
        """Handle pre-solver errors (422), Step 6 post-solve validation failure (200 FAILED), and unexpected errors (500)."""
        # 1. Pre-solver blocking configuration error -> 422 structured payload
        bad_fixture = _build_api_strict_fixture()
        del bad_fixture.weekly_off_policies["E001"]
        del bad_fixture.weekly_off_policy_records["E001"]
        bad_fixture.unresolved_policy_employees.add("E001")

        with patch("app.solver.orchestrator.load_scheduling_data", return_value=bad_fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}},
        ):
            res_pre = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT"},
                headers=self.ops_headers,
            )
        self.assertEqual(res_pre.status_code, 422)
        detail_pre = res_pre.json()["detail"]
        if detail_pre.get("roster_run_id") is not None:
            self._created_run_ids.append(detail_pre["roster_run_id"])
        self.assertEqual(detail_pre["code"], "PRE_SOLVER_VALIDATION_FAILED")
        self.assertFalse(detail_pre["is_publishable"])
        self.assertTrue(any(e["code"] == "MISSING_WEEKLY_OFF_POLICY" for e in detail_pre["errors"]))

        # 2. Solver returns OPTIMAL, but Step 6 rejects missing active qualification -> 200 with is_valid=False & is_publishable=False
        qual_fail_fixture = _build_api_strict_fixture()
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=qual_fail_fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": set()},
        ):
            res_post_fail = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "max_time_in_seconds": 10.0},
                headers=self.ops_headers,
            )
        self.assertEqual(res_post_fail.status_code, 200)
        b_pf = res_post_fail.json()
        self._created_run_ids.append(b_pf["roster_run_id"])
        self.assertEqual(b_pf["solver_status"], "OPTIMAL")
        self.assertEqual(b_pf["validation_status"], "FAILED")
        self.assertEqual(b_pf["recommended_run_status"], "FAILED")
        self.assertFalse(b_pf["is_valid"])
        self.assertFalse(b_pf["is_publishable"])
        self.assertTrue(
            any(c["conflict_code"] == "UNQUALIFIED_PROCESS_ASSIGNMENT" for c in b_pf["hard_constraint_errors"])
        )

        # 3. Prior-month context key mismatch -> ValueError -> 422
        res_ctx_err = self.client.post(
            "/api/v1/rosters/generate",
            json={
                "year": 2026,
                "month": 12,
                "mode": "STRICT",
                "prior_month_context": {
                    "E001": {"employee_id": "E999", "carry_forward_sevenths": 0}
                },
            },
            headers=self.ops_headers,
        )
        self.assertEqual(res_ctx_err.status_code, 422)
        self.assertEqual(res_ctx_err.json()["detail"]["code"], "INVALID_GENERATION_CONFIGURATION")

        # 4. Unexpected internal exception -> safe 500 JSON response
        with patch(
            "app.solver.orchestrator.load_scheduling_data",
            side_effect=RuntimeError("simulated database failure"),
        ):
            res_500 = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT"},
                headers=self.ops_headers,
            )
        self.assertEqual(res_500.status_code, 500)
        self.assertEqual(res_500.json()["detail"]["code"], "ROSTER_GENERATION_INTERNAL_ERROR")
        self.assertNotIn("simulated database failure", res_500.json()["detail"]["message"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

