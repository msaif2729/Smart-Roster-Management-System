"""API, workflow, RBAC, concurrency, superseding, and audit tests for Step 10D Roster Approval & Publishing."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, time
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
    RosterApproval,
    RosterAssignment,
    RosterChangeLog,
    RosterDaySchedule,
    RosterRun,
)
from app.solver.data_loader import (
    AssignmentData,
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    PodData,
    PublicHolidayData,
    WeeklyOffPolicyData,
    WorkingRuleData,
)
from app.tests.test_pre_solver_validator import build_valid_fixture


def _ensure_user(
    db,
    username: str,
    email: str,
    role: str,
    *,
    employee_id: str | None = None,
    is_active: bool = True,
) -> AppUser:
    user = db.query(AppUser).filter(AppUser.username == username).first()
    if user is None:
        user = AppUser(
            username=username,
            email=email,
            hashed_password=hash_password("DataStraw@2026"),
            role=role,
            employee_id=employee_id,
            is_active=is_active,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def _build_two_pod_strict_fixture(year: int = 2026, month: int = 12):
    """Build valid 2-employee, 2-pod (E001->POD01, E002->POD02) STRICT fixture."""
    data = build_valid_fixture(year, month)

    pol1 = WeeklyOffPolicyData("WOP001", "E001", 1, "FIXED", [6], date(2026, 1, 1), None, True)
    pol2 = WeeklyOffPolicyData("WOP002", "E002", 1, "FIXED", [6], date(2026, 1, 1), None, True)
    cap1 = CapacityData("CAP001", "E001", 8.0, 56.0, 11.0, date(2026, 1, 1), None, False)
    cap2 = CapacityData("CAP002", "E002", 8.0, 56.0, 11.0, date(2026, 1, 1), None, False)

    data.pods["POD02"] = PodData(
        pod_id="POD02",
        pod_code="POD-B",
        pod_name="Conversion Operations",
        lead_employee_id="E002",
    )
    data.employees["E002"] = EmployeeData(
        "E002", "EMP002", "Pod B Employee", "e002@datastraw.in", "POD02", 8.0, 56.0
    )
    data.capacities = {"E001": cap1, "E002": cap2}
    data.capacity_records = {"E001": [cap1], "E002": [cap2]}
    data.weekly_off_policies = {"E001": pol1, "E002": pol2}
    data.weekly_off_policy_records = {"E001": [pol1], "E002": [pol2]}
    data.daily_capacity = {
        (eid, d): (cap1 if eid == "E001" else cap2)
        for eid in ("E001", "E002")
        for d in data.dates
    }
    data.daily_weekly_off_policy = {
        (eid, d): (pol1 if eid == "E001" else pol2)
        for eid in ("E001", "E002")
        for d in data.dates
    }

    wr = WorkingRuleData(
        "WR001",
        "B001",
        "P001",
        {i: (i != 6) for i in range(7)},
        "CLOSED",
        date(2026, 1, 1),
        None,
    )
    data.working_rules = {("B001", "P001"): [wr]}
    cov = CoverageRequirementData("COV001", "B001", "P001", 1, 2, 3.0, 180, date(2026, 1, 1), None)
    data.coverage_requirements = {("B001", "P001"): [cov]}
    data.public_holidays = {}

    data.daily_coverage = {}
    data.operating_processes = {d: set() for d in data.dates}
    for d in data.dates:
        if d.weekday() == 6:
            continue
        data.operating_processes[d].add(("B001", "P001"))
        data.daily_coverage[("B001", "P001", d)] = (1, 2, 3.0)

    data.assignments = [
        AssignmentData("A1", "E001", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True),
        AssignmentData("A2", "E002", "B001", "P001", "PRIMARY", False, True, 2, date(2026, 1, 1), None, True),
    ]
    data.eligible_brand_processes = {"E001": {("B001", "P001")}, "E002": {("B001", "P001")}}
    data.daily_eligibility = {
        (eid, d): {("B001", "P001")}
        for eid in ("E001", "E002")
        for d in data.dates
    }
    data.daily_assignment_type = {
        (eid, d, "B001", "P001"): "PRIMARY"
        for eid in ("E001", "E002")
        for d in data.dates
    }
    return data


class TestApprovalsAndPublishingAPI(unittest.TestCase):
    """Step 10D Approval Workflow & Atomic Publishing Test Suite."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        cls.admin_user = _ensure_user(cls.db, "admin", "admin@datastraw.in", "ADMIN")
        cls.ops_user = _ensure_user(cls.db, "ops_manager", "ops@datastraw.in", "OPERATIONS_MANAGER")
        cls.pod1_user = _ensure_user(
            cls.db, "step10d_lead_pod01", "lead.pod01@datastraw.in", "POD_LEAD", employee_id="E001"
        )
        cls.pod2_user = _ensure_user(
            cls.db, "step10d_lead_pod02", "lead.pod02@datastraw.in", "POD_LEAD", employee_id="E002"
        )
        _ensure_user(
            cls.db, "step10d_inactive", "step10d.inactive@datastraw.in", "OPERATIONS_MANAGER", is_active=False
        )
        cls._temp_usernames = ["step10d_lead_pod01", "step10d_lead_pod02", "step10d_inactive"]

        cls.admin_headers = {"Authorization": f"Bearer {create_access_token(subject='admin', role='ADMIN')}"}
        cls.ops_headers = {
            "Authorization": f"Bearer {create_access_token(subject='ops_manager', role='OPERATIONS_MANAGER')}"
        }
        cls.pod1_headers = {
            "Authorization": f"Bearer {create_access_token(subject='step10d_lead_pod01', role='POD_LEAD')}"
        }
        cls.pod2_headers = {
            "Authorization": f"Bearer {create_access_token(subject='step10d_lead_pod02', role='POD_LEAD')}"
        }
        cls.inactive_headers = {
            "Authorization": f"Bearer {create_access_token(subject='step10d_inactive', role='OPERATIONS_MANAGER')}"
        }

    @classmethod
    def tearDownClass(cls):
        cls.db.rollback()
        if cls._temp_usernames:
            cls.db.execute(
                text("DELETE FROM app_users WHERE username = ANY(:names)"),
                {"names": cls._temp_usernames},
            )
            cls.db.commit()
        cls.db.close()

    def setUp(self):
        self._created_run_ids: list[int] = []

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
                text("DELETE FROM roster_approvals WHERE roster_run_id = ANY(:ids)"),
                {"ids": self._created_run_ids},
            )
            self.db.execute(
                text("DELETE FROM roster_change_logs WHERE roster_run_id = ANY(:ids)"),
                {"ids": self._created_run_ids},
            )
            self.db.execute(
                text("DELETE FROM roster_runs WHERE roster_run_id = ANY(:ids)"),
                {"ids": self._created_run_ids},
            )
            self.db.commit()
            self._created_run_ids.clear()

    def _generate_strict_run(self, data, *, year: int = 2026, month: int = 12, name: str = "10D Strict"):
        quals = {"E001": {"P001"}, "E002": {"P001"}}
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value=quals,
        ):
            resp = self.client.post(
                "/api/v1/rosters/generate",
                json={
                    "year": year,
                    "month": month,
                    "mode": "STRICT",
                    "region_code": "IN-MH",
                    "roster_name": name,
                    "max_time_in_seconds": 10.0,
                },
                headers=self.ops_headers,
            )
        if resp.status_code != 200:
            bad_rid = resp.json().get("detail", {}).get("roster_run_id")
            if bad_rid:
                self._created_run_ids.append(bad_rid)
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self._created_run_ids.append(body["roster_run_id"])
        return body

    def _insert_run_with_status(
        self,
        *,
        status: str,
        mode: str = "STRICT",
        month: date = date(2026, 12, 1),
        notes: dict | None = None,
    ) -> RosterRun:
        run = RosterRun(
            roster_name=f"Synthetic {mode} {status}",
            roster_month=month,
            mode=mode,
            status=status,
            solver_status=status if status in {"OPTIMAL", "FEASIBLE", "INFEASIBLE", "FAILED"} else "OPTIMAL",
            solver_time_seconds=0.1,
            created_by_user_id=self.ops_user.user_id,
            notes=json.dumps(notes or {"region_code": "IN-MH"}),
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        self._created_run_ids.append(int(run.roster_run_id))
        return run

    # ------------------------------------------------------------------
    # Scenarios 1, 3, 4, 5, 6, 12, 14, 17: Full happy path + RBAC + immutability
    # ------------------------------------------------------------------
    def test_01_full_approval_workflow_pod_isolation_publish_immutability_and_audit(self):
        data = _build_two_pod_strict_fixture(2026, 12)
        gen = self._generate_strict_run(data, name="10D Primary Run")
        run_id = gen["roster_run_id"]
        quals = {"E001": {"P001"}, "E002": {"P001"}}

        # Unauthenticated requests -> 401
        self.assertEqual(self.client.get("/api/v1/rosters/approvals/pending").status_code, 401)
        self.assertEqual(self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/submit").status_code, 401)
        self.assertEqual(self.client.post(f"/api/v1/rosters/runs/{run_id}/publish").status_code, 401)

        # POD_LEAD and inactive user cannot submit or publish -> 403
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/submit", headers=self.pod1_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/publish", headers=self.pod1_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/submit", headers=self.inactive_headers).status_code,
            403,
        )

        # Scenario 11: Publish before submission -> 422
        with patch("app.solver.approval_service.load_scheduling_data", return_value=data), patch(
            "app.solver.approval_service._load_active_employee_qualifications", return_value=quals
        ):
            unsub_pub = self.client.post(f"/api/v1/rosters/runs/{run_id}/publish", headers=self.ops_headers)
            self.assertEqual(unsub_pub.status_code, 422, unsub_pub.text)

        # Scenario 1: Valid roster submission creates POD01, POD02, and OPERATIONS_MANAGER PENDING slots
        sub_resp = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/submit",
            json={"notes": "Ready for Dec 2026 sign-off"},
            headers=self.ops_headers,
        )
        self.assertEqual(sub_resp.status_code, 200, sub_resp.text)
        sub_json = sub_resp.json()
        self.assertEqual(sub_json["approval_status"], "PENDING_APPROVAL")
        self.assertEqual(sub_json["current_submission_round"], 1)
        self.assertEqual(sub_json["required_pod_approvals"], 2)
        self.assertEqual(sub_json["completed_pod_approvals"], 0)
        self.assertFalse(sub_json["can_publish"])
        self.assertIsNotNone(sub_json["roster_detail"])
        self.assertEqual(len(sub_json["roster_detail"]["day_schedules"]), 2 * 31)

        # Duplicate submission -> 409
        dup_sub = self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/submit", headers=self.ops_headers)
        self.assertEqual(dup_sub.status_code, 409)

        # Retrieve pending approvals: POD1 only sees POD01; Ops sees all pending slots
        pend_pod1 = self.client.get("/api/v1/rosters/approvals/pending", headers=self.pod1_headers).json()
        self.assertTrue(all(item["pod_id"] == "POD01" for item in pend_pod1["items"]))
        self.assertTrue(any(item["roster_run_id"] == run_id and item["can_current_user_act"] for item in pend_pod1["items"]))

        # Scenario 4: POD1 lead CANNOT approve or reject POD02 -> 403
        cross_pod = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"pod_id": "POD02", "comments": "Cross-pod attempt"},
            headers=self.pod1_headers,
        )
        self.assertEqual(cross_pod.status_code, 403, cross_pod.text)

        cross_pod_rej = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/reject",
            json={"pod_id": "POD02", "reason": "Cross-pod reject attempt"},
            headers=self.pod1_headers,
        )
        self.assertEqual(cross_pod_rej.status_code, 403, cross_pod_rej.text)

        # Scenario 5 guard: Operations Manager cannot grant final approval while pod approvals remain PENDING -> 409
        early_ops = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"comments": "Trying final before pods"},
            headers=self.ops_headers,
        )
        self.assertEqual(early_ops.status_code, 409, early_ops.text)

        # Scenario 3: POD1 lead approves POD01
        ok_pod1 = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"comments": "POD01 schedule looks good"},
            headers=self.pod1_headers,
        )
        self.assertEqual(ok_pod1.status_code, 200, ok_pod1.text)
        self.assertEqual(ok_pod1.json()["completed_pod_approvals"], 1)

        # Scenario 6: Duplicate POD01 approval prevented -> 409
        dup_pod1 = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"pod_id": "POD01"},
            headers=self.pod1_headers,
        )
        self.assertEqual(dup_pod1.status_code, 409, dup_pod1.text)

        # POD2 lead approves POD02
        ok_pod2 = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"pod_id": "POD02", "comments": "POD02 approved"},
            headers=self.pod2_headers,
        )
        self.assertEqual(ok_pod2.status_code, 200, ok_pod2.text)
        self.assertEqual(ok_pod2.json()["pending_pod_approvals"], 0)

        # Scenario 11: Publish while Operations Manager approval is still pending -> 422
        with patch("app.solver.approval_service.load_scheduling_data", return_value=data), patch(
            "app.solver.approval_service._load_active_employee_qualifications", return_value=quals
        ):
            no_ops_pub = self.client.post(f"/api/v1/rosters/runs/{run_id}/publish", headers=self.ops_headers)
            self.assertEqual(no_ops_pub.status_code, 422, no_ops_pub.text)

        # Scenario 5: Operations Manager grants final approval
        ops_ok = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            json={"comments": "Final OPS sign-off"},
            headers=self.ops_headers,
        )
        self.assertEqual(ops_ok.status_code, 200, ops_ok.text)
        self.assertEqual(ops_ok.json()["approval_status"], "APPROVED")
        self.assertTrue(ops_ok.json()["can_publish"])

        # Duplicate final approval prevented -> 409
        dup_ops = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            headers=self.admin_headers,
        )
        self.assertEqual(dup_ops.status_code, 409, dup_ops.text)

        # Scenario 12: Successful atomic publishing
        with patch("app.solver.approval_service.load_scheduling_data", return_value=data), patch(
            "app.solver.approval_service._load_active_employee_qualifications", return_value=quals
        ):
            pub_resp = self.client.post(
                f"/api/v1/rosters/runs/{run_id}/publish",
                json={"notes": "Official Dec 2026 publish"},
                headers=self.ops_headers,
            )
        self.assertEqual(pub_resp.status_code, 200, pub_resp.text)
        pub_json = pub_resp.json()
        self.assertEqual(pub_json["status"], "PUBLISHED")
        self.assertIsNotNone(pub_json["published_at"])
        self.assertEqual(pub_json["superseded_run_ids"], [])
        self.assertEqual(pub_json["change_log"]["change_type"], "PUBLISH")

        # Scenario 14: Published roster manual edit rejected -> 409
        with patch("app.solver.override_service.load_scheduling_data", return_value=data), patch(
            "app.solver.override_service._load_active_employee_qualifications", return_value=quals
        ):
            ov_pub = self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json={
                    "reason": "Attempt edit on published run",
                    "edits": [
                        {
                            "edit_type": "SHIFT",
                            "employee_id": "E001",
                            "work_date": "2026-12-01",
                            "shift_id": "SH001",
                        }
                    ],
                },
                headers=self.ops_headers,
            )
            self.assertEqual(ov_pub.status_code, 409, ov_pub.text)

        # Scenario 17: Approval & publish audit history verified
        hist = self.client.get(
            f"/api/v1/rosters/runs/{run_id}/approvals/history",
            headers=self.pod1_headers,
        )
        self.assertEqual(hist.status_code, 200, hist.text)
        hist_json = hist.json()
        self.assertEqual(len(hist_json["approvals"]), 3)
        change_types = [cl["change_type"] for cl in hist_json["audit_logs"]]
        self.assertIn("APPROVAL", change_types)
        self.assertIn("PUBLISH", change_types)

    # ------------------------------------------------------------------
    # Scenarios 2, 8, 9, 10: Invalid submissions & publish rejections
    # ------------------------------------------------------------------
    def test_02_reject_invalid_diagnostic_infeasible_failed_validation_runs(self):
        # Diagnostic run
        diag_run = self._insert_run_with_status(
            status="FEASIBLE",
            mode="DIAGNOSTIC",
            notes={
                "region_code": "IN-MH",
                "validation_status": "PASSED_WITH_WARNINGS",
                "independent_validation_completed": True,
                "is_valid": False,
                "is_publishable": False,
            },
        )
        # Infeasible, Failed, Generating, Draft, Superseded runs
        inf_run = self._insert_run_with_status(status="INFEASIBLE", mode="STRICT")
        fail_run = self._insert_run_with_status(status="FAILED", mode="STRICT")
        gen_run = self._insert_run_with_status(status="GENERATING", mode="STRICT")
        draft_run = self._insert_run_with_status(status="DRAFT", mode="STRICT")
        sup_run = self._insert_run_with_status(status="SUPERSEDED", mode="STRICT")

        for r_obj in (diag_run, inf_run, fail_run, gen_run, draft_run):
            sub_r = self.client.post(
                f"/api/v1/rosters/runs/{r_obj.roster_run_id}/approvals/submit",
                headers=self.ops_headers,
            )
            self.assertEqual(sub_r.status_code, 422, f"{r_obj.mode}/{r_obj.status}: {sub_r.text}")

            pub_r = self.client.post(
                f"/api/v1/rosters/runs/{r_obj.roster_run_id}/publish",
                headers=self.ops_headers,
            )
            self.assertEqual(pub_r.status_code, 422, f"publish {r_obj.mode}/{r_obj.status}: {pub_r.text}")

        # SUPERSEDED -> 409
        self.assertEqual(
            self.client.post(
                f"/api/v1/rosters/runs/{sup_run.roster_run_id}/publish",
                headers=self.ops_headers,
            ).status_code,
            409,
        )

        # Scenario 10: Live independent validation fails right before publish even if approved
        data = _build_two_pod_strict_fixture(2026, 12)
        gen = self._generate_strict_run(data, name="10D Tampered Before Publish")
        rid = gen["roster_run_id"]
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/submit", headers=self.ops_headers).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/approve", headers=self.pod1_headers).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/approve", headers=self.pod2_headers).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/approve", headers=self.ops_headers).status_code,
            200,
        )
        # Tamper schedule row directly in DB so live Step 6 validation catches conflict!
        first_work = (
            self.db.query(RosterDaySchedule)
            .filter(
                RosterDaySchedule.roster_run_id == rid,
                RosterDaySchedule.employee_id == "E001",
                RosterDaySchedule.status == "WORK",
            )
            .first()
        )
        first_work.status = "WEEKLY_OFF"
        first_work.shift_id = None
        first_work.assigned_hours = 0
        self.db.commit()

        quals = {"E001": {"P001"}, "E002": {"P001"}}
        with patch("app.solver.approval_service.load_scheduling_data", return_value=data), patch(
            "app.solver.approval_service._load_active_employee_qualifications", return_value=quals
        ):
            tampered_pub = self.client.post(f"/api/v1/rosters/runs/{rid}/publish", headers=self.ops_headers)
            self.assertEqual(tampered_pub.status_code, 422, tampered_pub.text)
            self.assertEqual(tampered_pub.json()["detail"]["code"], "INDEPENDENT_VALIDATION_FAILED_ON_PUBLISH")

    # ------------------------------------------------------------------
    # Scenario 7: Rejection with mandatory reason, resubmission round & history preservation
    # ------------------------------------------------------------------
    def test_03_rejection_mandatory_reason_resubmission_and_history_preservation(self):
        data = _build_two_pod_strict_fixture(2026, 12)
        gen = self._generate_strict_run(data, name="10D Reject & Resubmit")
        run_id = gen["roster_run_id"]

        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/submit", headers=self.ops_headers).status_code,
            200,
        )
        # Blank rejection reason -> 422
        blank_rej = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/reject",
            json={"reason": "   "},
            headers=self.pod1_headers,
        )
        self.assertEqual(blank_rej.status_code, 422)

        # POD1 approves, then OPS rejects with explicit reason
        self.assertEqual(
            self.client.post(f"/api/v1/rosters/runs/{run_id}/approvals/approve", headers=self.pod1_headers).status_code,
            200,
        )
        ops_rej = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/reject",
            json={"reason": "Swap E001 and E002 on Dec 15 before publish"},
            headers=self.ops_headers,
        )
        self.assertEqual(ops_rej.status_code, 200, ops_rej.text)
        self.assertEqual(ops_rej.json()["approval_status"], "REJECTED")

        # Remaining pending pod in rejected round cannot be approved -> 409
        after_rej_app = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/approve",
            headers=self.pod2_headers,
        )
        self.assertEqual(after_rej_app.status_code, 409)

        # Resubmit creates round 2 while preserving round 1 APPROVED + REJECTED history!
        resub = self.client.post(
            f"/api/v1/rosters/runs/{run_id}/approvals/submit",
            json={"notes": "Resubmitted round 2"},
            headers=self.admin_headers,
        )
        self.assertEqual(resub.status_code, 200, resub.text)
        self.assertEqual(resub.json()["current_submission_round"], 2)
        self.assertEqual(resub.json()["approval_status"], "PENDING_APPROVAL")

        hist = self.client.get(
            f"/api/v1/rosters/runs/{run_id}/approvals/history",
            headers=self.ops_headers,
        ).json()
        self.assertEqual(len(hist["approvals"]), 6)  # 3 rows from round 1 + 3 rows from round 2
        self.assertTrue(any(a["submission_round"] == 1 and a["decision"] == "REJECTED" for a in hist["approvals"]))

    # ------------------------------------------------------------------
    # Scenarios 13, 14, 15, 16: Superseding, Rollback, & Concurrent Publishing
    # ------------------------------------------------------------------
    def test_04_superseding_rollback_and_concurrent_publishing_protection(self):
        data = _build_two_pod_strict_fixture(2026, 12)
        quals = {"E001": {"P001"}, "E002": {"P001"}}

        def _make_approved_run(label: str) -> int:
            g = self._generate_strict_run(data, name=label)
            rid = g["roster_run_id"]
            self.assertEqual(
                self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/submit", headers=self.ops_headers).status_code,
                200,
            )
            self.assertEqual(
                self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/approve", headers=self.pod1_headers).status_code,
                200,
            )
            self.assertEqual(
                self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/approve", headers=self.pod2_headers).status_code,
                200,
            )
            self.assertEqual(
                self.client.post(f"/api/v1/rosters/runs/{rid}/approvals/approve", headers=self.ops_headers).status_code,
                200,
            )
            return rid

        r1_id = _make_approved_run("10D Run 1")
        r2_id = _make_approved_run("10D Run 2")
        r3_id = _make_approved_run("10D Run 3")

        with patch("app.solver.approval_service.load_scheduling_data", return_value=data), patch(
            "app.solver.approval_service._load_active_employee_qualifications", return_value=quals
        ):
            # Publish Run 1
            p1 = self.client.post(f"/api/v1/rosters/runs/{r1_id}/publish", headers=self.ops_headers)
            self.assertEqual(p1.status_code, 200, p1.text)
            r1_pub_at = p1.json()["published_at"]

            # Scenario 16: Simulate DB commit failure while publishing Run 2 -> Run 1 stays PUBLISHED!
            with patch("sqlalchemy.orm.Session.commit", side_effect=IntegrityError("stmt", {}, Exception("boom"))):
                fail_p2 = self.client.post(f"/api/v1/rosters/runs/{r2_id}/publish", headers=self.ops_headers)
                self.assertEqual(fail_p2.status_code, 500)

            self.db.expire_all()
            self.assertEqual(self.db.get(RosterRun, r1_id).status, "PUBLISHED")
            self.assertEqual(self.db.get(RosterRun, r2_id).status, "OPTIMAL")

            # Scenario 13: Publish Run 2 -> Run 1 becomes SUPERSEDED while keeping its historical data & published_at
            p2 = self.client.post(f"/api/v1/rosters/runs/{r2_id}/publish", headers=self.admin_headers)
            self.assertEqual(p2.status_code, 200, p2.text)
            self.assertEqual(p2.json()["superseded_run_ids"], [r1_id])

            self.db.expire_all()
            r1_db = self.db.get(RosterRun, r1_id)
            self.assertEqual(r1_db.status, "SUPERSEDED")
            self.assertIsNotNone(r1_db.published_at)
            self.assertEqual(r1_db.published_at.isoformat().split("+")[0], r1_pub_at.split("+")[0].replace("Z", ""))

            # Edit on SUPERSEDED Run 1 rejected with 409
            with patch("app.solver.override_service.load_scheduling_data", return_value=data), patch(
                "app.solver.override_service._load_active_employee_qualifications", return_value=quals
            ):
                ov_sup = self.client.put(
                    f"/api/v1/rosters/runs/{r1_id}/overrides",
                    json={
                        "edits": [
                            {
                                "edit_type": "SHIFT",
                                "employee_id": "E001",
                                "work_date": "2026-12-01",
                                "shift_id": "SH001",
                            }
                        ]
                    },
                    headers=self.ops_headers,
                )
                self.assertEqual(ov_sup.status_code, 409)

            # Scenario 15a: Two concurrent publish requests for Run 3 -> 1 wins (200), 1 gets 409 ALREADY_PUBLISHED
            def _post_pub(target_id: int):
                local_client = TestClient(app)
                return local_client.post(
                    f"/api/v1/rosters/runs/{target_id}/publish",
                    headers=self.ops_headers,
                )

            with ThreadPoolExecutor(max_workers=2) as pool:
                f_a = pool.submit(_post_pub, r3_id)
                f_b = pool.submit(_post_pub, r3_id)
                res_a, res_b = f_a.result(), f_b.result()
            self.assertEqual(sorted([res_a.status_code, res_b.status_code]), [200, 409])

            # Exactly ONE PUBLISHED run exists in Dec 2026 (Run 3); Run 1 and Run 2 are SUPERSEDED
            self.db.expire_all()
            pub_runs = (
                self.db.query(RosterRun)
                .filter(RosterRun.roster_month == date(2026, 12, 1), RosterRun.status == "PUBLISHED")
                .all()
            )
            self.assertEqual([int(r.roster_run_id) for r in pub_runs], [r3_id])
            self.assertEqual(self.db.get(RosterRun, r2_id).status, "SUPERSEDED")


if __name__ == "__main__":
    unittest.main()
