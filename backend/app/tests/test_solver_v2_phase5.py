"""Focused Phase 5 tests for V2 API Dispatch, RBAC, Lifecycle Compatibility & Historical Context."""

import copy
from datetime import date, datetime, timezone
import json
import os
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.roster import (
    RosterApproval,
    RosterAssignment,
    RosterChangeLog,
    RosterConflict,
    RosterDaySchedule,
    RosterReplacementOffObligation,
    RosterRun,
)
from app.models.scheduling import CompOff
from app.solver_v2.cp_solver import solve_v2_roster as real_solve_v2_roster


class TestSolverV2Phase5APIDispatchAndLifecycle(unittest.TestCase):
    """Phase 5 end-to-end API dispatch, lifecycle compatibility, RBAC & history tests."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_url = os.environ.get(
            "DATASTRAW_V2_TEST_DB_URL",
            "postgresql+psycopg2://postgres:saif2729@localhost:5432/datastraw_roster_v2_dev",
        )
        cls.engine = create_engine(cls.db_url, pool_pre_ping=True)
        cls.V2SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)
        cls._prev_overrides = dict(app.dependency_overrides)

        def _override_get_db():
            db = cls.V2SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_get_db
        cls.client = TestClient(app)

        cls.admin_headers = {
            "Authorization": f"Bearer {create_access_token(subject='admin', role='ADMIN')}"
        }
        cls.ops_headers = {
            "Authorization": f"Bearer {create_access_token(subject='ops_manager', role='OPERATIONS_MANAGER')}"
        }
        cls.pod_lead_headers = {
            "Authorization": f"Bearer {create_access_token(subject='pod_lead', role='POD_LEAD')}"
        }

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(cls._prev_overrides)
        cls.engine.dispose()

    def setUp(self) -> None:
        self.db: Session = self.V2SessionLocal()
        self.assertEqual(self.db.execute(text("SELECT current_database()")).scalar_one(), "datastraw_roster_v2_dev")
        self._created_run_ids: list[int] = []

    def tearDown(self) -> None:
        self.db.rollback()
        if self._created_run_ids:
            self.db.execute(
                delete(RosterChangeLog).filter(RosterChangeLog.roster_run_id.in_(self._created_run_ids))
            )
            self.db.execute(
                delete(RosterApproval).filter(RosterApproval.roster_run_id.in_(self._created_run_ids))
            )
            self.db.execute(
                delete(RosterReplacementOffObligation).filter(
                    RosterReplacementOffObligation.origin_roster_run_id.in_(self._created_run_ids)
                    | RosterReplacementOffObligation.roster_run_id.in_(self._created_run_ids)
                )
            )
            self.db.execute(delete(RosterRun).filter(RosterRun.roster_run_id.in_(self._created_run_ids)))
            self.db.commit()
            self._created_run_ids.clear()
        self.db.close()

    def test_01_v1_default_explicit_v2_dispatch_and_invalid_engine_rejected(self) -> None:
        """V1 remains default when omitted; explicit v2 dispatches to V2; invalid engine returns 422."""
        sentinel = {"detail": "mocked"}
        _ = sentinel

        # 1. Default (omitted solver_engine) -> calls V1 orchestrator only
        with patch("app.api.routes.rosters.generate_roster_workflow") as mock_v1, patch(
            "app.api.routes.rosters.generate_v2_roster_workflow"
        ) as mock_v2:
            mock_v1.return_value = self._dummy_gen_response(solver_engine="v1")
            res_default = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT"},
                headers=self.ops_headers,
            )
            self.assertEqual(res_default.status_code, 200, res_default.text)
            self.assertEqual(res_default.json()["solver_engine"], "v1")
            self.assertEqual(mock_v1.call_count, 1)
            self.assertEqual(mock_v2.call_count, 0)
            self.assertEqual(mock_v1.call_args.kwargs["request"].solver_engine, "v1")

        # 2. Explicit v1 -> calls V1 orchestrator only
        with patch("app.api.routes.rosters.generate_roster_workflow") as mock_v1, patch(
            "app.api.routes.rosters.generate_v2_roster_workflow"
        ) as mock_v2:
            mock_v1.return_value = self._dummy_gen_response(solver_engine="v1")
            res_v1 = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v1"},
                headers=self.ops_headers,
            )
            self.assertEqual(res_v1.status_code, 200)
            self.assertEqual(mock_v1.call_count, 1)
            self.assertEqual(mock_v2.call_count, 0)

        # 3. Explicit v2 -> calls V2 orchestrator only
        with patch("app.api.routes.rosters.generate_roster_workflow") as mock_v1, patch(
            "app.api.routes.rosters.generate_v2_roster_workflow"
        ) as mock_v2:
            mock_v2.return_value = self._dummy_gen_response(solver_engine="v2")
            res_v2 = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
                headers=self.ops_headers,
            )
            self.assertEqual(res_v2.status_code, 200)
            self.assertEqual(res_v2.json()["solver_engine"], "v2")
            self.assertEqual(mock_v1.call_count, 0)
            self.assertEqual(mock_v2.call_count, 1)

        # 4. Invalid engine names rejected -> 422 without touching DB
        for bad_engine in ("v3", "V2", "auto", "", 123):
            res_bad = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": bad_engine},
                headers=self.ops_headers,
            )
            self.assertEqual(res_bad.status_code, 422, f"Expected 422 for solver_engine={bad_engine!r}")
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), 0)

    def test_02_v2_generation_retrieval_conflicts_preferences_replacements_and_rbac(self) -> None:
        """Full V2 STRICT & DIAGNOSTIC API generation, retrieval, preference outcomes, obligations & RBAC."""
        comp_off_before = self.db.execute(select(CompOff)).all()

        # Unauthenticated & POD_LEAD cannot generate V2
        res_unauth = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
        )
        self.assertEqual(res_unauth.status_code, 401)

        res_pod = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
            headers=self.pod_lead_headers,
        )
        self.assertEqual(res_pod.status_code, 403)

        # ADMIN & OPERATIONS_MANAGER can generate V2; never auto-published
        res_strict = self.client.post(
            "/api/v1/rosters/generate",
            json={
                "year": 2026,
                "month": 12,
                "mode": "STRICT",
                "region_code": "IN-MH",
                "solver_engine": "v2",
                "roster_name": "Phase5 V2 Dec 2026 Strict",
            },
            headers=self.ops_headers,
        )
        self.assertEqual(res_strict.status_code, 200, res_strict.text)
        body = res_strict.json()
        run_id = body["roster_run_id"]
        self._created_run_ids.append(run_id)

        self.assertEqual(body["solver_engine"], "v2")
        self.assertTrue(body["persisted"])
        self.assertIsNone(body["published_at"])
        self.assertEqual(body["recommended_run_status"], "OPTIMAL")
        self.assertTrue(body["is_valid"])
        self.assertEqual(body["validation_status"], "PASSED_WITH_WARNINGS")
        # Cold-start missing history must block default publishability until explicitly acknowledged
        self.assertFalse(body["is_publishable"])
        self.assertTrue(body["historical_context_status"]["requires_cold_start_acknowledgement"])
        self.assertFalse(body["historical_context_status"]["cold_start_acknowledged"])
        self.assertEqual(len(body["day_schedules"]), 30 * 31)
        self.assertEqual(body["summary"]["backup_assignments"], 0)
        self.assertGreater(len(body["preference_conflicts"]), 0)
        self.assertGreater(len(body["preference_outcomes"]), 0)
        self.assertTrue(any(p.get("unsatisfied_reason") for p in body["preference_outcomes"] if not p["satisfied"]))
        self.assertEqual(len(body["replacement_off_requirements"]), 1)
        rep = body["replacement_off_requirements"][0]
        self.assertEqual(rep["employee_id"], "E028")
        self.assertEqual(rep["holiday_date"], "2026-12-25")
        self.assertEqual(rep["status"], "PENDING_MANAGER_SELECTION")
        self.assertFalse(rep["auto_approved_comp_off"])

        # Retrieval APIs: legacy POD_LEAD must be denied (403), accessible by OPS/ADMIN
        self.assertEqual(
            self.client.get("/api/v1/rosters/runs?year=2026&month=12", headers=self.pod_lead_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.pod_lead_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/rosters/runs/{run_id}/replacement-offs", headers=self.pod_lead_headers).status_code,
            403,
        )

        list_resp = self.client.get("/api/v1/rosters/runs?year=2026&month=12", headers=self.ops_headers)
        self.assertEqual(list_resp.status_code, 200)
        list_item = next(i for i in list_resp.json()["items"] if i["roster_run_id"] == run_id)
        self.assertEqual(list_item["solver_engine"], "v2")
        self.assertFalse(list_item["is_publishable"])
        self.assertEqual(list_item["pending_replacement_offs_count"], 1)

        detail_resp = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers)
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.json()
        self.assertEqual(detail["solver_engine"], "v2")
        self.assertFalse(detail["is_publishable"])
        self.assertEqual(detail["summary"]["total_day_schedules"], 30 * 31)
        self.assertGreater(len(detail["preference_conflicts"]), 0)
        self.assertGreater(len(detail["preference_outcomes"]), 0)
        self.assertTrue(any(w["preferences_evaluated"] > 0 for w in detail["employee_workloads"].values()))
        self.assertEqual(len(detail["replacement_off_requirements"]), 1)
        self.assertIsNotNone(detail["historical_context_status"])

        rep_list_resp = self.client.get(
            f"/api/v1/rosters/runs/{run_id}/replacement-offs", headers=self.ops_headers
        )
        self.assertEqual(rep_list_resp.status_code, 200)
        self.assertEqual(rep_list_resp.json()["pending_count"], 1)
        ob_id = rep_list_resp.json()["items"][0]["obligation_id"]
        self.assertGreater(len(rep_list_resp.json()["items"][0]["eligible_candidate_dates"]), 0)

        # POD_LEAD write and approval/rejection actions must ALL be denied cleanly (403)
        self.assertEqual(
            self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-01", "shift_id": "SH001"}]},
                headers=self.pod_lead_headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                json={"selected_replacement_date": rep_list_resp.json()["items"][0]["eligible_candidate_dates"][0]},
                headers=self.pod_lead_headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/submit", headers=self.pod_lead_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/approve", headers=self.pod_lead_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/rosters/runs/{run_id}/approvals/reject",
                json={"reason": "Unauthorized pod lead reject"},
                headers=self.pod_lead_headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/publish", headers=self.pod_lead_headers).status_code,
            403,
        )

        # DIAGNOSTIC V2 via ADMIN stays non-publishable and cannot be submitted or published
        res_diag = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "DIAGNOSTIC", "solver_engine": "v2"},
            headers=self.admin_headers,
        )
        self.assertEqual(res_diag.status_code, 200)
        b_diag = res_diag.json()
        self._created_run_ids.append(b_diag["roster_run_id"])
        self.assertEqual(b_diag["solver_engine"], "v2")
        self.assertFalse(b_diag["is_publishable"])
        self.assertIsNone(b_diag["published_at"])
        self.assertEqual(
            self.client.post(
                f"/api/v1/rosters/runs/{b_diag['roster_run_id']}/approvals/submit", headers=self.admin_headers
            ).status_code,
            422,
        )

        # Zero comp_offs auto-created
        self.assertEqual(len(self.db.execute(select(CompOff)).all()), len(comp_off_before))

    def test_03_historical_context_missing_partial_and_verified_prior_month(self) -> None:
        """Missing prior month requires auditable ack; partial history blocks publish; complete history passes cleanly."""
        # 1. Missing prior month (no published 2026-11 in DB) -> generation works, NOT publishable by default
        res_no_hist = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
            headers=self.ops_headers,
        )
        self.assertEqual(res_no_hist.status_code, 200)
        b_nh = res_no_hist.json()
        dec_cold_id = b_nh["roster_run_id"]
        self._created_run_ids.append(dec_cold_id)

        self.assertEqual(b_nh["validation_status"], "PASSED_WITH_WARNINGS")
        self.assertTrue(b_nh["is_valid"])
        self.assertFalse(b_nh["is_publishable"])
        self.assertIn("cold start", b_nh["publishability_reason"].lower())
        warn_codes = {w["conflict_code"] for w in b_nh["warnings"]}
        self.assertIn("HISTORICAL_REST_DATA_MISSING", warn_codes)
        self.assertIn("HISTORICAL_CAPACITY_DATA_MISSING", warn_codes)
        hc_nh = b_nh["historical_context_status"]
        self.assertEqual(hc_nh["historical_status"], "COLD_START_MISSING")
        self.assertFalse(hc_nh["has_published_prior_month"])
        self.assertFalse(hc_nh["boundary_checks_fully_verified"])
        self.assertTrue(hc_nh["requires_cold_start_acknowledgement"])
        self.assertFalse(hc_nh["cold_start_acknowledged"])
        self.assertIn("DAY_1_SHIFT_REST", hc_nh["unverified_checks"])
        self.assertIn("BOUNDARY_WEEK_CAPACITY", hc_nh["unverified_checks"])

        # Unacknowledged cold-start roster CANNOT be submitted or published
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{dec_cold_id}/approvals/submit", headers=self.ops_headers).status_code,
            422,
        )
        # Blank acknowledgement reason rejected -> 422; POD_LEAD -> 403
        self.assertEqual(
            self.client.post(
                f"/api/v1/rosters/runs/{dec_cold_id}/approvals/submit",
                json={"acknowledge_missing_prior_history": True, "acknowledgement_reason": "   "},
                headers=self.ops_headers,
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/rosters/runs/{dec_cold_id}/approvals/submit",
                json={"acknowledge_missing_prior_history": True, "acknowledgement_reason": "Attempt by pod lead"},
                headers=self.pod_lead_headers,
            ).status_code,
            403,
        )

        # Authorized ADMIN explicit acknowledgement permits submit/approve/publish, creates audit log,
        # and NEVER alters validation_status or boundary_checks_fully_verified!
        sub_ack = self.client.post(
            f"/api/v1/rosters/runs/{dec_cold_id}/approvals/submit",
            json={
                "acknowledge_missing_prior_history": True,
                "acknowledgement_reason": "Initial cold-start rollout reviewed by Admin",
            },
            headers=self.admin_headers,
        )
        self.assertEqual(sub_ack.status_code, 200, sub_ack.text)
        ack_detail = sub_ack.json()["roster_detail"]
        self.assertEqual(ack_detail["validation_status"], "PASSED_WITH_WARNINGS")
        self.assertFalse(ack_detail["historical_context_status"]["boundary_checks_fully_verified"])
        self.assertTrue(ack_detail["historical_context_status"]["cold_start_acknowledged"])
        self.assertEqual(ack_detail["historical_context_status"]["acknowledged_by"], "admin")

        ack_logs = self.db.scalars(
            select(RosterChangeLog).filter(
                RosterChangeLog.roster_run_id == dec_cold_id,
                RosterChangeLog.entity_type == "HISTORICAL_CONTEXT_ACK",
            )
        ).all()
        self.assertEqual(len(ack_logs), 1)
        self.assertEqual(ack_logs[0].after_data["boundary_checks_fully_verified"], False)

        # Complete cold-start publish via ADMIN (no POD_LEAD needed) and verify warnings remain
        pub_cold = self._approve_and_publish_run(dec_cold_id, already_submitted=True, actor_headers=self.admin_headers)
        self.assertEqual(pub_cold["status"], "PUBLISHED")
        self.assertEqual(pub_cold["validation_status"], "PASSED_WITH_WARNINGS")
        post_pub_detail = self.client.get(f"/api/v1/rosters/runs/{dec_cold_id}", headers=self.ops_headers).json()
        self.assertFalse(post_pub_detail["historical_context_status"]["boundary_checks_fully_verified"])
        self.assertGreater(len(post_pub_detail["warnings"]), 0)

        # 2. Publish 2026-11 V2 run cleanly, then generate 2026-12 -> full boundary verification -> PASSED & normal publish!
        res_nov = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 11, "mode": "STRICT", "solver_engine": "v2"},
            headers=self.ops_headers,
        )
        self.assertEqual(res_nov.status_code, 200)
        nov_id = res_nov.json()["roster_run_id"]
        self._created_run_ids.append(nov_id)
        self._approve_and_publish_run(
            nov_id,
            submit_json={
                "acknowledge_missing_prior_history": True,
                "acknowledgement_reason": "Nov 2026 cold-start baseline approved",
            },
        )

        res_with_hist = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
            headers=self.ops_headers,
        )
        self.assertEqual(res_with_hist.status_code, 200)
        b_wh = res_with_hist.json()
        self._created_run_ids.append(b_wh["roster_run_id"])
        self.assertEqual(b_wh["validation_status"], "PASSED")
        self.assertTrue(b_wh["is_publishable"])
        hc_wh = b_wh["historical_context_status"]
        self.assertEqual(hc_wh["historical_status"], "COMPLETE")
        self.assertTrue(hc_wh["has_published_prior_month"])
        self.assertEqual(hc_wh["published_prior_run_id"], nov_id)
        self.assertTrue(hc_wh["boundary_checks_fully_verified"])
        self.assertEqual(hc_wh["unverified_checks"], [])
        pub_wh = self._approve_and_publish_run(b_wh["roster_run_id"])
        self.assertEqual(pub_wh["status"], "PUBLISHED")
        self.assertEqual(pub_wh["validation_status"], "PASSED")

        # 3. Partial prior history: remove Nov 30 schedule for E030 without fabricating -> warns cleanly & BLOCKS publishing
        self.db.execute(
            delete(RosterDaySchedule).filter(
                RosterDaySchedule.roster_run_id == nov_id,
                RosterDaySchedule.employee_id == "E030",
                RosterDaySchedule.work_date == date(2026, 11, 30),
            )
        )
        self.db.commit()

        res_partial = self.client.post(
            "/api/v1/rosters/generate",
            json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
            headers=self.ops_headers,
        )
        self.assertEqual(res_partial.status_code, 200)
        b_pt = res_partial.json()
        part_id = b_pt["roster_run_id"]
        self._created_run_ids.append(part_id)
        self.assertEqual(b_pt["validation_status"], "PASSED_WITH_WARNINGS")
        self.assertFalse(b_pt["is_publishable"])
        pt_warn_codes = {w["conflict_code"] for w in b_pt["warnings"]}
        self.assertIn("PARTIAL_HISTORICAL_REST_DATA_MISSING", pt_warn_codes)
        self.assertEqual(b_pt["historical_context_status"]["historical_status"], "PARTIAL_MISSING")
        self.assertFalse(b_pt["historical_context_status"]["boundary_checks_fully_verified"])

        # Partial missing history CANNOT be submitted or bypassed with cold-start ack!
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{part_id}/approvals/submit", headers=self.ops_headers).status_code,
            422,
        )
        sub_pt_ack = self.client.post(
            f"/api/v1/rosters/runs/{part_id}/approvals/submit",
            json={"acknowledge_missing_prior_history": True, "acknowledgement_reason": "Try bypass partial"},
            headers=self.admin_headers,
        )
        self.assertEqual(sub_pt_ack.status_code, 422)
        self.assertEqual(
            self.client.post(
                f"/api/v1/rosters/runs/{part_id}/publish",
                json={"acknowledge_missing_prior_history": True, "acknowledgement_reason": "Try bypass partial"},
                headers=self.admin_headers,
            ).status_code,
            422,
        )

    def test_04_v2_replacement_offs_manual_overrides_and_admin_ops_approvals_with_legacy_pods(self) -> None:
        """V2 supports replacement-offs, overrides, ADMIN/OPS approvals (no POD_LEAD), and legacy pending POD_LEAD rows."""
        comp_off_before = self.db.execute(select(CompOff)).all()
        res = self.client.post(
            "/api/v1/rosters/generate",
            json={
                "year": 2026,
                "month": 12,
                "mode": "STRICT",
                "solver_engine": "v2",
                "roster_name": "Phase5 Full Lifecycle V2",
            },
            headers=self.ops_headers,
        )
        self.assertEqual(res.status_code, 200)
        run_id = res.json()["roster_run_id"]
        self._created_run_ids.append(run_id)

        # 1. Select replacement weekly-off date for E028 (2026-12-25)
        reps = self.client.get(f"/api/v1/rosters/runs/{run_id}/replacement-offs", headers=self.ops_headers).json()
        self.assertEqual(reps["pending_count"], 1)
        ob = reps["items"][0]
        ob_id = ob["obligation_id"]
        elig_dates = ob["eligible_candidate_dates"]
        self.assertGreater(len(elig_dates), 0)

        sel_resp = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
            json={"selected_replacement_date": elig_dates[0], "resolution_notes": "Manager selected off"},
            headers=self.ops_headers,
        )
        self.assertEqual(sel_resp.status_code, 200, sel_resp.text)
        sel_body = sel_resp.json()
        self.assertEqual(sel_body["obligation"]["status"], "RESOLVED")
        self.assertEqual(sel_body["obligation"]["selected_replacement_date"], elig_dates[0])
        self.assertEqual(sel_body["pending_replacement_offs_count"], 0)
        self.assertTrue(sel_body["is_valid"])

        # 2. Invalid manual override rejected 422 cleanly
        detail = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        self.assertEqual(detail["solver_engine"], "v2")
        leave_cell = next((s for s in detail["day_schedules"] if s["status"] == "LEAVE"), None)
        if leave_cell is not None:
            bad_edit = self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={
                    "edits": [
                        {
                            "edit_type": "DAY_STATUS",
                            "employee_id": leave_cell["employee_id"],
                            "work_date": leave_cell["work_date"],
                            "status": "WORK",
                            "shift_id": "SH001",
                        }
                    ],
                    "reason": "Should fail absence validation",
                },
                headers=self.ops_headers,
            )
            self.assertEqual(bad_edit.status_code, 422, bad_edit.text)

        # 3. Valid manual override: adjust shift on a WORK day -> 200 & preserves solver_engine="v2"
        by_emp_date = {(s["employee_id"], s["work_date"]): s for s in detail["day_schedules"]}
        work_cell = None
        new_shift_id = None
        for s in detail["day_schedules"]:
            if s["status"] != "WORK":
                continue
            d_obj = date.fromisoformat(s["work_date"])
            prev_s = by_emp_date.get((s["employee_id"], date.fromordinal(d_obj.toordinal() - 1).isoformat()))
            next_s = by_emp_date.get((s["employee_id"], date.fromordinal(d_obj.toordinal() + 1).isoformat()))
            if s["shift_id"] == "SH001" and s["assigned_hours"] <= 7.0:
                if (not prev_s or prev_s["shift_id"] != "SH003") and (not next_s or next_s["shift_id"] in {None, "SH001", "SH002", "SH003"}):
                    work_cell = s
                    new_shift_id = "SH002"
                    break
            elif s["shift_id"] in {"SH002", "SH003"}:
                work_cell = s
                new_shift_id = "SH001"
                break
        self.assertIsNotNone(work_cell)
        good_edit = self.client.put(
            f"/api/v1/rosters/runs/{run_id}/overrides",
            json={
                "edits": [
                    {
                        "edit_type": "SHIFT",
                        "employee_id": work_cell["employee_id"],
                        "work_date": work_cell["work_date"],
                        "shift_id": new_shift_id,
                        "reason": "Phase5 shift adjustment",
                    }
                ],
                "reason": "Phase5 valid edit",
            },
            headers=self.ops_headers,
        )
        self.assertEqual(good_edit.status_code, 200, good_edit.text)
        edit_body = good_edit.json()
        self.assertEqual(edit_body["solver_engine"], "v2")
        self.assertGreaterEqual(edit_body["applied_changes_count"], 1)
        self.assertTrue(edit_body["is_valid"])

        # 4. ADMIN submit -> reject -> resubmit -> legacy pending POD_LEAD row injected -> OPS approves -> ADMIN publishes
        sub1 = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/submit",
            json={"acknowledge_missing_prior_history": True, "acknowledgement_reason": "Cold-start acknowledged for round 1"},
            headers=self.admin_headers,
        )
        self.assertEqual(sub1.status_code, 200, sub1.text)
        self.assertEqual(sub1.json()["required_pod_approvals"], 0)
        self.assertEqual(len(sub1.json()["current_round_approvals"]), 1)
        self.assertEqual(sub1.json()["current_round_approvals"][0]["approval_role"], "OPERATIONS_MANAGER")

        # POD_LEAD cannot approve or reject -> 403
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/approve", json={}, headers=self.pod_lead_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/reject", json={"reason": "No pod reject"}, headers=self.pod_lead_headers).status_code,
            403,
        )

        # ADMIN can reject cleanly
        rej1 = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/reject",
            json={"reason": "Admin requests round 2 verification"},
            headers=self.admin_headers,
        )
        self.assertEqual(rej1.status_code, 200, rej1.text)
        self.assertEqual(rej1.json()["approval_status"], "REJECTED")

        # OPERATIONS_MANAGER resubmits round 2
        sub2 = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/submit",
            json={"acknowledge_missing_prior_history": True, "acknowledgement_reason": "Round 2 cold-start confirmed"},
            headers=self.ops_headers,
        )
        self.assertEqual(sub2.status_code, 200, sub2.text)
        self.assertEqual(sub2.json()["current_submission_round"], 2)

        # Inject a legacy PENDING POD_LEAD approval row to prove it does NOT block OPS/ADMIN approval or publish
        legacy_pod_row = RosterApproval(
            roster_run_id=run_id,
            pod_id="POD01",
            submission_round=2,
            approval_role="POD_LEAD",
            decision="PENDING",
        )
        self.db.add(legacy_pod_row)
        self.db.commit()
        self.db.refresh(legacy_pod_row)

        # OPERATIONS_MANAGER approves round 2 directly without POD_LEAD approval
        ops_app = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"comments": "OPS approves directly"},
            headers=self.ops_headers,
        )
        self.assertEqual(ops_app.status_code, 200, ops_app.text)
        self.assertEqual(ops_app.json()["approval_status"], "APPROVED")
        self.assertTrue(ops_app.json()["can_publish"])

        # ADMIN publishes atomically (live validation re-run right before publish)
        pub_resp = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/publish",
            json={"notes": "Published by Admin"},
            headers=self.admin_headers,
        )
        self.assertEqual(pub_resp.status_code, 200, pub_resp.text)
        pub_body = pub_resp.json()
        self.assertEqual(pub_body["status"], "PUBLISHED")
        self.assertEqual(pub_body["solver_engine"], "v2")
        self.assertEqual(pub_body["validation_status"], "PASSED_WITH_WARNINGS")
        self.assertIsNotNone(pub_body["published_at"])

        # Verify bypassed legacy pod ID was audited
        hist_logs = self.db.scalars(
            select(RosterChangeLog).filter(
                RosterChangeLog.roster_run_id == run_id,
                RosterChangeLog.entity_type == "ROSTER_APPROVAL",
            )
        ).all()
        self.assertTrue(
            any(
                int(legacy_pod_row.approval_id) in (cl.after_data or {}).get("bypassed_legacy_pod_pending_ids", [])
                for cl in hist_logs
            )
        )

        # Published V2 run rejects subsequent overrides with 409 ROSTER_ALREADY_PUBLISHED
        post_pub_edit = self.client.put(
            f"/api/v1/rosters/runs/{run_id}/overrides",
            json={
                "edits": [
                    {
                        "edit_type": "SHIFT",
                        "employee_id": work_cell["employee_id"],
                        "work_date": work_cell["work_date"],
                        "shift_id": "SH001",
                    }
                ]
            },
            headers=self.ops_headers,
        )
        self.assertEqual(post_pub_edit.status_code, 409)
        self.assertEqual(len(self.db.execute(select(CompOff)).all()), len(comp_off_before))

    def test_05_v2_failure_pre_solver_invalid_strict_and_atomic_rollback(self) -> None:
        """Invalid STRICT V2 result rejected before persistence; DB failures roll back atomically."""
        # 1. Spoof invalid STRICT result -> validator catches error -> orchestrator blocks persistence -> 422
        def _tamper_solve(*args, **kwargs):
            res = real_solve_v2_roster(*args, **kwargs)
            res.day_schedules.pop()
            return res

        with patch("app.solver_v2.orchestrator.solve_v2_roster", side_effect=_tamper_solve):
            res_inv = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
                headers=self.ops_headers,
            )
        self.assertEqual(res_inv.status_code, 422, res_inv.text)
        self.assertEqual(res_inv.json()["detail"]["code"], "INVALID_V2_ROSTER_RESULT")
        self.assertFalse(res_inv.json()["detail"]["is_publishable"])
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), 0)

        # 2. Pre-solver validation failure in V2 -> 422 + FAILED audit row with solver_engine='v2' and 0 schedules
        from app.solver_v2.data_loader import load_v2_scheduling_data as real_load_v2

        def _bad_data_loader(*args, **kwargs):
            d = real_load_v2(*args, **kwargs)
            d.shifts.clear()
            return d

        with patch("app.solver_v2.orchestrator.load_v2_scheduling_data", side_effect=_bad_data_loader):
            res_pre = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
                headers=self.ops_headers,
            )
        self.assertEqual(res_pre.status_code, 422, res_pre.text)
        pre_detail = res_pre.json()["detail"]
        self.assertEqual(pre_detail["code"], "PRE_SOLVER_VALIDATION_FAILED")
        if pre_detail.get("roster_run_id") is not None:
            self._created_run_ids.append(pre_detail["roster_run_id"])
            failed_run = self.db.get(RosterRun, pre_detail["roster_run_id"])
            self.assertEqual(failed_run.status, "FAILED")
            self.assertEqual(json.loads(failed_run.notes)["solver_engine"], "v2")
            self.assertEqual(
                self.db.query(RosterDaySchedule).filter(RosterDaySchedule.roster_run_id == failed_run.roster_run_id).count(),
                0,
            )

        # 3. Database IntegrityError during persistence -> 500 + complete rollback (zero partial child rows)
        before_runs = self.db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one()
        before_confs = self.db.execute(text("SELECT count(*) FROM roster_conflicts")).scalar_one()
        with patch.object(Session, "commit", side_effect=IntegrityError("stmt", {}, Exception("db fail"))):
            res_err = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2026, "month": 12, "mode": "STRICT", "solver_engine": "v2"},
                headers=self.ops_headers,
            )
        self.assertEqual(res_err.status_code, 500)
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), before_runs)
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM roster_day_schedules")).scalar_one(), 0)
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM roster_assignments")).scalar_one(), 0)
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM roster_conflicts")).scalar_one(), before_confs)
        self.assertEqual(
            self.db.execute(text("SELECT count(*) FROM roster_replacement_off_obligations")).scalar_one(), 0
        )

    def _approve_and_publish_run(
        self,
        run_id: int,
        *,
        already_submitted: bool = False,
        submit_json: dict | None = None,
        actor_headers: dict | None = None,
    ) -> dict:
        hdrs = actor_headers or self.ops_headers
        if not already_submitted:
            s = self.client.post(
                f"/api/v1/rosters/runs/{run_id}/approvals/submit",
                json=submit_json or {},
                headers=hdrs,
            )
            self.assertEqual(s.status_code, 200, s.text)

        r_ops = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"comments": "Manager approval"},
            headers=hdrs,
        )
        self.assertEqual(r_ops.status_code, 200, r_ops.text)

        r_pub = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/publish",
            json={"notes": "Explicit manager publish"},
            headers=hdrs,
        )
        self.assertEqual(r_pub.status_code, 200, r_pub.text)
        return r_pub.json()

    @staticmethod
    def _dummy_gen_response(*, solver_engine: str) -> dict:
        now = datetime.now(timezone.utc)
        return {
            "roster_run_id": 999999,
            "roster_name": "Mocked",
            "solver_engine": solver_engine,
            "persisted": True,
            "created_at": now.isoformat(),
            "published_at": None,
            "year": 2026,
            "month": 12,
            "start_date": "2026-12-01",
            "end_date": "2026-12-31",
            "mode": "STRICT",
            "region_code": "IN-MH",
            "recommended_run_status": "OPTIMAL",
            "is_valid": True,
            "is_publishable": True,
            "publishability_reason": "Mocked",
            "pre_solver_valid": True,
            "pre_solver_blocking_errors": [],
            "pre_solver_warnings": [],
            "solver_status": "OPTIMAL",
            "has_solution": True,
            "solver_feasible": True,
            "solver_optimal": True,
            "objective_value": 0.0,
            "runtime_seconds": 0.01,
            "stage_results": [],
            "solver_statistics": {
                "total_runtime_seconds": 0.01,
                "total_solver_wall_time_seconds": 0.01,
                "total_conflicts": 0,
                "total_branches": 0,
                "num_employees": 0,
                "num_dates": 31,
                "total_shifts_assigned": 0,
                "total_process_allocations": 0,
                "total_backup_allocations": 0,
                "total_temporary_allocations": 0,
                "total_shortage_headcount": 0,
                "shortage_events_count": 0,
                "employee_shift_counts": {},
                "status_counts": {},
                "stages_required": 1,
                "stages_completed": 1,
                "stages_optimal": 1,
                "all_required_stages_optimal": True,
                "non_optimal_stage_indices": [],
            },
            "validation_status": "PASSED",
            "independent_validation_completed": True,
            "validation_error_count": 0,
            "validation_warning_count": 0,
            "validation_info_count": 0,
            "day_schedules": [],
            "assignments": [],
            "coverage_results": [],
            "employee_workloads": {},
            "weekly_off_ledgers": {},
            "replacement_off_requirements": [],
            "conflicts": [],
            "hard_constraint_errors": [],
            "diagnostic_shortages": [],
            "warnings": [],
            "preference_conflicts": [],
            "preference_outcomes": [],
            "historical_context_status": None,
            "summary": {
                "num_employees": 0,
                "num_dates": 31,
                "total_day_schedules": 0,
                "status_counts": {},
                "total_assignments": 0,
                "primary_assignments": 0,
                "backup_assignments": 0,
                "temporary_assignments": 0,
                "operating_coverage_slots": 0,
                "coverage_met_slots": 0,
                "coverage_understaffed_slots": 0,
                "coverage_overstaffed_slots": 0,
                "total_shortage_headcount": 0,
                "total_conflicts": 0,
                "hard_error_count": 0,
                "diagnostic_shortage_count": 0,
                "warning_count": 0,
                "preference_conflict_count": 0,
                "pending_replacement_offs_count": 0,
                "preferences_evaluated": 0,
                "preferences_satisfied": 0,
                "preferences_unmet": 0,
            },
        }


if __name__ == "__main__":
    unittest.main(verbosity=2)
