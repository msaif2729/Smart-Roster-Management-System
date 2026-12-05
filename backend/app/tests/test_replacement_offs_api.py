"""API, carry-forward, concurrency, RBAC, and DB integrity tests for Step 10C Replacement Weekly-Off Management."""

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
    RosterAssignment,
    RosterChangeLog,
    RosterDaySchedule,
    RosterReplacementOffObligation,
    RosterRun,
)
from app.solver.data_loader import (
    AbsenceRecord,
    AssignmentData,
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    PublicHolidayData,
    WeeklyOffPolicyData,
    WorkingRuleData,
)
from app.tests.test_pre_solver_validator import build_valid_fixture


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


def _build_replacement_fixture(
    year: int = 2026,
    month: int = 12,
    *,
    e001_fixed_weekdays: list[int] | None = None,
    holidays: list[tuple[str, date, str]] | None = None,
    min_staff: int = 0,
    max_staff: int = 2,
    add_e029_backup: bool = True,
    close_fridays: bool = False,
    e001_absences: list[tuple[date, str, str]] | None = None,
):
    """Build clean Dec 2026 / Jan 2027 fixture referencing real PostgreSQL IDs."""
    data = build_valid_fixture(year, month)

    fixed_days = e001_fixed_weekdays if e001_fixed_weekdays is not None else [4]
    pol1 = WeeklyOffPolicyData("WOP001", "E001", 1, "FIXED", list(fixed_days), date(2026, 1, 1), None, True)
    data.weekly_off_policies = {"E001": pol1}
    data.weekly_off_policy_records = {"E001": [pol1]}

    cap1 = CapacityData("CAP001", "E001", 8.0, 56.0, 11.0, date(2026, 1, 1), None, False)
    data.capacities = {"E001": cap1}
    data.capacity_records = {"E001": [cap1]}
    data.daily_capacity = {("E001", d): cap1 for d in data.dates}
    data.daily_weekly_off_policy = {("E001", d): pol1 for d in data.dates}

    if add_e029_backup:
        data.employees["E029"] = EmployeeData(
            "E029", "EMP029", "Backup Emp", "e029@datastraw.in", "POD01", 8.0, 56.0
        )
        cap2 = CapacityData("CAP029", "E029", 8.0, 56.0, 11.0, date(2026, 1, 1), None, False)
        pol2 = WeeklyOffPolicyData("WOP029", "E029", 1, "FIXED", [6], date(2026, 1, 1), None, True)
        data.capacities["E029"] = cap2
        data.capacity_records["E029"] = [cap2]
        data.weekly_off_policies["E029"] = pol2
        data.weekly_off_policy_records["E029"] = [pol2]
        for d in data.dates:
            data.daily_capacity[("E029", d)] = cap2
            data.daily_weekly_off_policy[("E029", d)] = pol2

    # Holidays: default Dec 25 (Fri, weekday=4) on Dec 2026
    if holidays is not None:
        data.public_holidays = {
            h_date: PublicHolidayData(hid, hname, h_date, "IN-MH")
            for hid, h_date, hname in holidays
        }
    elif year == 2026 and month == 12:
        data.public_holidays = {
            date(2026, 12, 25): PublicHolidayData("HOL2026_12_25", "Christmas", date(2026, 12, 25), "IN-MH")
        }
    else:
        data.public_holidays = {}

    wr = WorkingRuleData(
        "WR001",
        "B001",
        "P001",
        {i: (i != 6 and not (close_fridays and i == 4)) for i in range(7)},
        "CLOSED",
        date(2026, 1, 1),
        None,
    )
    data.working_rules = {("B001", "P001"): [wr]}
    cov = CoverageRequirementData("COV001", "B001", "P001", min_staff, max_staff, 3.0, 180, date(2026, 1, 1), None)
    data.coverage_requirements = {("B001", "P001"): [cov]}

    data.daily_coverage = {}
    data.operating_processes = {d: set() for d in data.dates}
    for d in data.dates:
        if d.weekday() == 6 or (close_fridays and d.weekday() == 4) or d in data.public_holidays:
            continue
        data.operating_processes[d].add(("B001", "P001"))
        data.daily_coverage[("B001", "P001", d)] = (min_staff, max_staff, 3.0)

    data.assignments = [
        AssignmentData("A1", "E001", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True),
    ]
    data.eligible_brand_processes = {"E001": {("B001", "P001")}}
    data.daily_eligibility = {("E001", d): {("B001", "P001")} for d in data.dates}
    data.daily_assignment_type = {("E001", d, "B001", "P001"): "PRIMARY" for d in data.dates}
    if add_e029_backup:
        data.assignments.append(
            AssignmentData("A2", "E029", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True)
        )
        data.eligible_brand_processes["E029"] = {("B001", "P001")}
        for d in data.dates:
            data.daily_eligibility[("E029", d)] = {("B001", "P001")}
            data.daily_assignment_type[("E029", d, "B001", "P001")] = "PRIMARY"

    data.absences = {}
    if e001_absences:
        for abs_d, abs_type, src_id in e001_absences:
            src_tbl = (
                "leave_requests"
                if abs_type == "LEAVE"
                else ("comp_offs" if abs_type == "COMP_OFF" else "employee_unavailability")
            )
            data.absences[("E001", abs_d)] = AbsenceRecord("E001", abs_d, abs_type, src_id, src_tbl)
            if not add_e029_backup and ("B001", "P001", abs_d) in data.daily_coverage:
                data.daily_coverage[("B001", "P001", abs_d)] = (0, max_staff, 3.0)

    return data


class TestReplacementOffsAPI(unittest.TestCase):
    """Step 10C Replacement Weekly-Off Management API & Persistence Test Suite."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        cls.admin_user = _ensure_user(cls.db, "admin", "admin@datastraw.in", "ADMIN", True)
        cls.ops_user = _ensure_user(cls.db, "ops_manager", "ops@datastraw.in", "OPERATIONS_MANAGER", True)
        cls.pod_user = _ensure_user(cls.db, "pod_lead", "podlead@datastraw.in", "POD_LEAD", True)
        _ensure_user(cls.db, "step10c_inactive", "step10c_inactive@datastraw.in", "OPERATIONS_MANAGER", False)
        cls._created_temp_usernames = ["step10c_inactive"]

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
            "Authorization": f"Bearer {create_access_token(subject='step10c_inactive', role='OPERATIONS_MANAGER')}"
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
                text("DELETE FROM roster_runs WHERE roster_run_id = ANY(:ids)"),
                {"ids": self._created_run_ids},
            )
            self.db.commit()
            self._created_run_ids.clear()

    def _generate_run(self, data, *, year: int, month: int, mode: str = "STRICT", name: str = "Step10C Test Run"):
        quals = {emp_id: {"P001"} for emp_id in data.employees}
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=data), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value=quals,
        ):
            resp = self.client.post(
                "/api/v1/rosters/generate",
                json={
                    "year": year,
                    "month": month,
                    "mode": mode,
                    "region_code": "IN-MH",
                    "roster_name": name,
                    "max_time_in_seconds": 10.0,
                },
                headers=self.ops_headers,
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self._created_run_ids.append(body["roster_run_id"])
        return body

    # ------------------------------------------------------------------
    # 1. List, detail, candidate evaluation & RBAC
    # ------------------------------------------------------------------
    def test_01_list_detail_candidates_and_rbac(self):
        data = _build_replacement_fixture(
            2026,
            12,
            min_staff=1,
            max_staff=2,
            add_e029_backup=True,
            e001_absences=[(date(2026, 12, 28), "LEAVE", "LV_28")],
        )
        gen = self._generate_run(data, year=2026, month=12, name="10C List & Candidates")
        run_id = gen["roster_run_id"]

        quals = {"E001": {"P001"}, "E029": {"P001"}}
        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            # Unauthenticated -> 401
            self.assertEqual(
                self.client.get(f"/api/v1/rosters/runs/{run_id}/replacement-offs").status_code,
                401,
            )
            # Legacy POD_LEAD -> GET 403; OPS -> GET 200
            self.assertEqual(
                self.client.get(
                    f"/api/v1/rosters/runs/{run_id}/replacement-offs?status=PENDING_MANAGER_SELECTION&employee_id=E001",
                    headers=self.pod_headers,
                ).status_code,
                403,
            )
            list_ops = self.client.get(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs?status=PENDING_MANAGER_SELECTION&employee_id=E001",
                headers=self.ops_headers,
            )
            self.assertEqual(list_ops.status_code, 200, list_ops.text)
            payload = list_ops.json()
            self.assertEqual(payload["roster_run_id"], run_id)
            self.assertEqual(payload["total_count"], 1)
            self.assertEqual(payload["pending_count"], 1)
            self.assertEqual(payload["resolved_count"], 0)
            item = payload["items"][0]
            ob_id = item["obligation_id"]
            self.assertEqual(item["origin_roster_run_id"], run_id)
            self.assertEqual(item["holiday_date"], "2026-12-25")
            self.assertEqual(item["original_fixed_weekly_off_date"], "2026-12-25")
            self.assertEqual(item["status"], "PENDING_MANAGER_SELECTION")
            self.assertFalse(item["auto_approved_comp_off"])
            # Dec 28 (LEAVE) and Dec 25 (holiday) must not appear as eligible candidates
            self.assertNotIn("2026-12-25", item["eligible_candidate_dates"])
            self.assertNotIn("2026-12-28", item["eligible_candidate_dates"])
            # Dec 27 (Sunday closed & UNSCHEDULED) is eligible without hurting Monday-Saturday min_staff=1
            self.assertIn("2026-12-27", item["eligible_candidate_dates"])

            # Single detail GET
            det_resp = self.client.get(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}",
                headers=self.ops_headers,
            )
            self.assertEqual(det_resp.status_code, 200, det_resp.text)
            self.assertEqual(det_resp.json()["obligation_id"], ob_id)

            # POD_LEAD select -> 403; inactive -> 403; unauth -> 401
            self.assertEqual(
                self.client.post(
                    f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                    json={"selected_replacement_date": "2026-12-27"},
                    headers=self.pod_headers,
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                    json={"selected_replacement_date": "2026-12-27"},
                    headers=self.inactive_headers,
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                    json={"selected_replacement_date": "2026-12-27"},
                ).status_code,
                401,
            )
            # Nonexistent obligation -> 404
            self.assertEqual(
                self.client.get(
                    f"/api/v1/rosters/runs/{run_id}/replacement-offs/99999999",
                    headers=self.ops_headers,
                ).status_code,
                404,
            )

    # ------------------------------------------------------------------
    # 2. Successful selection, schedule/assignment update, audit & no comp_offs
    # ------------------------------------------------------------------
    def test_02_select_valid_date_updates_schedule_assignments_audit_and_preserves_others(self):
        comp_offs_before = self.db.execute(text("SELECT COUNT(*) FROM comp_offs")).scalar()
        data = _build_replacement_fixture(2026, 12, min_staff=1, max_staff=2, add_e029_backup=True)
        gen = self._generate_run(data, year=2026, month=12, name="10C Valid Select")
        run_id = gen["roster_run_id"]

        quals = {"E001": {"P001"}, "E029": {"P001"}}
        # Ensure BOTH E001 and E029 are working on Dec 29 via Step 10B so E001 has a WORK assignment
        # removed and E029 keeps coverage >= min_staff=1 after replacement-off selection.
        scheds_dec29 = {
            s.employee_id: s.status
            for s in self.db.query(RosterDaySchedule)
            .filter(
                RosterDaySchedule.roster_run_id == run_id,
                RosterDaySchedule.work_date == date(2026, 12, 29),
            )
            .all()
        }
        edits_for_both = [
            {
                "edit_type": "DAY_STATUS",
                "employee_id": eid,
                "work_date": "2026-12-29",
                "status": "WORK",
                "shift_id": "SH001",
                "assignments": [{"brand_id": "B001", "process_id": "P001"}],
            }
            for eid in ("E001", "E029")
            if scheds_dec29.get(eid) != "WORK"
        ]
        if edits_for_both:
            with patch("app.solver.override_service.load_scheduling_data", return_value=data), patch(
                "app.solver.override_service._load_active_employee_qualifications",
                return_value=quals,
            ):
                ov = self.client.put(
                    f"/api/v1/rosters/runs/{run_id}/overrides",
                    json={"reason": "Staff both E001 & E029 on Dec 29", "edits": edits_for_both},
                    headers=self.ops_headers,
                )
                self.assertEqual(ov.status_code, 200, ov.text)

        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            list_resp = self.client.get(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs",
                headers=self.ops_headers,
            ).json()
            item = list_resp["items"][0]
            ob_id = item["obligation_id"]
            self.assertIn("2026-12-29", item["eligible_candidate_dates"])

            other_date_asgs_before = self.db.query(RosterAssignment).filter(
                RosterAssignment.roster_run_id == run_id,
                RosterAssignment.work_date != date(2026, 12, 29),
            ).count()
            e029_dec29_before = self.db.query(RosterAssignment).filter(
                RosterAssignment.roster_run_id == run_id,
                RosterAssignment.employee_id == "E029",
                RosterAssignment.work_date == date(2026, 12, 29),
            ).count()
            self.assertEqual(e029_dec29_before, 1)

            sel_resp = self.client.post(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                json={
                    "selected_replacement_date": "2026-12-29",
                    "resolution_notes": "Manager approved Dec 29 replacement off for Christmas.",
                },
                headers=self.admin_headers,
            )
            self.assertEqual(sel_resp.status_code, 200, sel_resp.text)
            body = sel_resp.json()
            self.assertEqual(body["removed_assignments_count"], 1)
            self.assertEqual(body["obligation"]["status"], "RESOLVED")
            self.assertEqual(body["obligation"]["selected_replacement_date"], "2026-12-29")
            self.assertEqual(body["obligation"]["resolved_by_user_id"], self.admin_user.user_id)
            self.assertTrue(body["is_valid"])
            self.assertTrue(body["is_publishable"])
            self.assertEqual(body["pending_replacement_offs_count"], 0)
            self.assertEqual(body["updated_day_schedule"]["status"], "WEEKLY_OFF")
            self.assertIsNone(body["updated_day_schedule"]["shift_id"])
            self.assertEqual(body["change_log"]["entity_type"], "REPLACEMENT_OFF_OBLIGATION")
            self.assertEqual(body["change_log"]["entity_id"], str(ob_id))
            self.assertEqual(body["change_log"]["after_data"]["status"], "RESOLVED")

        self.db.expire_all()
        ob_row = self.db.get(RosterReplacementOffObligation, ob_id)
        self.assertEqual(ob_row.status, "RESOLVED")
        self.assertEqual(ob_row.selected_replacement_date, date(2026, 12, 29))

        dec29_sched = self.db.query(RosterDaySchedule).filter(
            RosterDaySchedule.roster_run_id == run_id,
            RosterDaySchedule.employee_id == "E001",
            RosterDaySchedule.work_date == date(2026, 12, 29),
        ).one()
        self.assertEqual(dec29_sched.status, "WEEKLY_OFF")
        self.assertIsNone(dec29_sched.shift_id)
        self.assertEqual(float(dec29_sched.assigned_hours), 0.0)

        # Target date E001 assignments removed cleanly; other dates & E029 completely untouched
        e001_dec29_asgs = self.db.query(RosterAssignment).filter(
            RosterAssignment.roster_run_id == run_id,
            RosterAssignment.employee_id == "E001",
            RosterAssignment.work_date == date(2026, 12, 29),
        ).count()
        self.assertEqual(e001_dec29_asgs, 0)
        self.assertEqual(
            self.db.query(RosterAssignment).filter(
                RosterAssignment.roster_run_id == run_id,
                RosterAssignment.work_date != date(2026, 12, 29),
            ).count(),
            other_date_asgs_before,
        )
        self.assertEqual(
            self.db.query(RosterAssignment).filter(
                RosterAssignment.roster_run_id == run_id,
                RosterAssignment.employee_id == "E029",
                RosterAssignment.work_date == date(2026, 12, 29),
            ).count(),
            e029_dec29_before,
        )

        # Zero comp_offs auto-created
        comp_offs_after = self.db.execute(text("SELECT COUNT(*) FROM comp_offs")).scalar()
        self.assertEqual(comp_offs_after, comp_offs_before)

        # Step 10A retrieval reflects resolved status & pending count = 0
        detail_after = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        self.assertEqual(detail_after["summary"]["pending_replacement_offs_count"], 0)
        self.assertEqual(detail_after["replacement_off_requirements"][0]["status"], "RESOLVED")
        self.assertEqual(detail_after["replacement_off_requirements"][0]["selected_replacement_date"], "2026-12-29")

        # Repeated selection rejected with 409 OBLIGATION_ALREADY_RESOLVED
        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            second_resp = self.client.post(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                json={"selected_replacement_date": "2026-12-30"},
                headers=self.admin_headers,
            )
            self.assertEqual(second_resp.status_code, 409, second_resp.text)
            self.assertEqual(second_resp.json()["detail"]["code"], "OBLIGATION_ALREADY_RESOLVED")

    # ------------------------------------------------------------------
    # 3. Rejection of coverage violation, absences, holiday, fixed off & rollback
    # ------------------------------------------------------------------
    def test_03_reject_invalid_dates_with_complete_rollback(self):
        # Single employee E001 with min_staff=1 -> taking ANY working day off causes COVERAGE_UNDERSTAFFED!
        # Holiday on Dec 18 (Fri) so Dec 25 (Fri) is an existing fixed weekly off >= holiday_date!
        data = _build_replacement_fixture(
            2026,
            12,
            e001_fixed_weekdays=[4],
            holidays=[("HOL2026_12_18", date(2026, 12, 18), "Special Holiday")],
            min_staff=1,
            max_staff=1,
            add_e029_backup=False,
            close_fridays=True,
            e001_absences=[
                (date(2026, 12, 20), "UNAVAILABLE", "UN_20"),
                (date(2026, 12, 27), "UNAVAILABLE", "UN_27"),
                (date(2026, 12, 28), "LEAVE", "LV_28"),
                (date(2026, 12, 29), "COMP_OFF", "CO_29"),
            ],
        )
        # Split coverage_requirements around Dec 28-29 so initial schedule is OPTIMAL and valid
        # (independent_validator checks coverage_requirements date ranges directly).
        data.coverage_requirements[("B001", "P001")] = [
            CoverageRequirementData("COV_P1", "B001", "P001", 1, 1, 3.0, 180, date(2026, 12, 1), date(2026, 12, 27)),
            CoverageRequirementData("COV_P2", "B001", "P001", 0, 1, 3.0, 180, date(2026, 12, 28), date(2026, 12, 29)),
            CoverageRequirementData("COV_P3", "B001", "P001", 1, 1, 3.0, 180, date(2026, 12, 30), date(2026, 12, 31)),
        ]
        gen = self._generate_run(data, year=2026, month=12, name="10C Reject Invalid Dates")
        run_id = gen["roster_run_id"]

        ob_row = self.db.query(RosterReplacementOffObligation).filter(
            RosterReplacementOffObligation.roster_run_id == run_id
        ).one()
        ob_id = int(ob_row.obligation_id)

        asg_count_before = self.db.query(RosterAssignment).filter(
            RosterAssignment.roster_run_id == run_id
        ).count()
        chg_count_before = self.db.query(RosterChangeLog).filter(
            RosterChangeLog.roster_run_id == run_id
        ).count()

        quals = {"E001": {"P001"}}
        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            # Warnings reported when no valid candidate dates remain in month
            list_json = self.client.get(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs",
                headers=self.ops_headers,
            ).json()
            self.assertEqual(list_json["items"][0]["eligible_candidate_dates"], [])
            self.assertTrue(list_json["items"][0]["requires_carry_forward_review"])
            self.assertGreater(len(list_json["items"][0]["validation_warnings"]), 0)

            bad_cases = [
                ("2026-12-30", "COVERAGE_UNDERSTAFFED"),  # Coverage shortfall
                ("2026-12-27", "REPLACEMENT_OFF_ON_UNAVAILABLE_OR_LEAVE_DAY"),  # Employee Unavailability
                ("2026-12-28", "REPLACEMENT_OFF_ON_UNAVAILABLE_OR_LEAVE_DAY"),  # Approved Leave
                ("2026-12-29", "REPLACEMENT_OFF_ON_UNAVAILABLE_OR_LEAVE_DAY"),  # Comp Off
                ("2026-12-18", "REPLACEMENT_OFF_ON_PUBLIC_HOLIDAY"),  # Public Holiday
                ("2026-12-25", "REPLACEMENT_OFF_ON_EXISTING_OR_FIXED_WEEKLY_OFF"),  # Fixed weekly off >= holiday
                ("2026-12-17", "REPLACEMENT_DATE_BEFORE_HOLIDAY"),  # Before holiday date
                ("2027-01-05", "OUT_OF_PERIOD_DATE"),  # Outside roster month
            ]
            for d_str, expected_code in bad_cases:
                resp = self.client.post(
                    f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                    json={"selected_replacement_date": d_str},
                    headers=self.ops_headers,
                )
                self.assertEqual(resp.status_code, 422, f"{d_str}: {resp.text}")
                codes = {v["code"] for v in resp.json()["detail"]["violations"]}
                self.assertIn(expected_code, codes, f"{d_str} got {codes}")

        # Complete rollback verified
        self.db.expire_all()
        ob_after = self.db.get(RosterReplacementOffObligation, ob_id)
        self.assertEqual(ob_after.status, "PENDING_MANAGER_SELECTION")
        self.assertIsNone(ob_after.selected_replacement_date)
        self.assertEqual(
            self.db.query(RosterAssignment).filter(RosterAssignment.roster_run_id == run_id).count(),
            asg_count_before,
        )
        self.assertEqual(
            self.db.query(RosterChangeLog).filter(RosterChangeLog.roster_run_id == run_id).count(),
            chg_count_before,
        )

    # ------------------------------------------------------------------
    # 4. Duplicate replacement date rejected (API 422 + PostgreSQL partial unique constraint)
    # ------------------------------------------------------------------
    def test_04_duplicate_replacement_date_selection_rejected(self):
        # Two Friday holidays in Dec 2026 (Dec 18 and Dec 25) -> 2 obligations for E001
        data = _build_replacement_fixture(
            2026,
            12,
            e001_fixed_weekdays=[4],
            holidays=[
                ("HOL2026_12_18", date(2026, 12, 18), "Holiday 1"),
                ("HOL2026_12_25", date(2026, 12, 25), "Holiday 2"),
            ],
            min_staff=0,
            max_staff=2,
            add_e029_backup=False,
        )
        gen = self._generate_run(data, year=2026, month=12, name="10C Duplicate Date")
        run_id = gen["roster_run_id"]
        obs = (
            self.db.query(RosterReplacementOffObligation)
            .filter(RosterReplacementOffObligation.roster_run_id == run_id)
            .order_by(RosterReplacementOffObligation.holiday_date.asc())
            .all()
        )
        self.assertEqual(len(obs), 2)
        ob1_id, ob2_id = int(obs[0].obligation_id), int(obs[1].obligation_id)

        quals = {"E001": {"P001"}}
        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            r1 = self.client.post(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob1_id}/select",
                json={"selected_replacement_date": "2026-12-29"},
                headers=self.ops_headers,
            )
            self.assertEqual(r1.status_code, 200, r1.text)

            r2 = self.client.post(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob2_id}/select",
                json={"selected_replacement_date": "2026-12-29"},
                headers=self.ops_headers,
            )
            self.assertEqual(r2.status_code, 422, r2.text)
            codes = {v["code"] for v in r2.json()["detail"]["violations"]}
            self.assertIn("DUPLICATE_REPLACEMENT_OFF_DATE_SELECTION", codes)

    # ------------------------------------------------------------------
    # 5. Cross-month carry-forward Dec -> Jan, failed run isolation & shared view
    # ------------------------------------------------------------------
    def test_05_cross_month_carry_forward_without_duplication_and_shared_resolution(self):
        dec_data = _build_replacement_fixture(2026, 12, min_staff=1, max_staff=2, add_e029_backup=True)
        dec_gen = self._generate_run(dec_data, year=2026, month=12, name="10C Dec Origin")
        dec_run_id = dec_gen["roster_run_id"]

        dec_ob = self.db.query(RosterReplacementOffObligation).filter(
            RosterReplacementOffObligation.origin_roster_run_id == dec_run_id
        ).one()
        orig_ob_id = int(dec_ob.obligation_id)

        # Failed Jan attempt (pre-solver invalid) must NOT steal or duplicate Dec obligation
        bad_jan = _build_replacement_fixture(2027, 1, min_staff=1, max_staff=2, add_e029_backup=True)
        del bad_jan.weekly_off_policies["E001"]
        del bad_jan.weekly_off_policy_records["E001"]
        bad_jan.unresolved_policy_employees.add("E001")
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=bad_jan), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value={"E001": {"P001"}, "E029": {"P001"}},
        ):
            fail_resp = self.client.post(
                "/api/v1/rosters/generate",
                json={"year": 2027, "month": 1, "mode": "STRICT", "region_code": "IN-MH"},
                headers=self.ops_headers,
            )
            self.assertEqual(fail_resp.status_code, 422)
            failed_run = self.db.query(RosterRun).order_by(RosterRun.roster_run_id.desc()).first()
            self._created_run_ids.append(int(failed_run.roster_run_id))

        self.db.expire_all()
        self.assertEqual(self.db.get(RosterReplacementOffObligation, orig_ob_id).roster_run_id, dec_run_id)

        # Now generate valid Jan 2027 run -> auto-carries unresolved Dec obligation on the SAME row
        jan_data = _build_replacement_fixture(2027, 1, min_staff=1, max_staff=2, add_e029_backup=True)
        jan_gen = self._generate_run(jan_data, year=2027, month=1, name="10C Jan Target")
        jan_run_id = jan_gen["roster_run_id"]

        # Regenerating a 2nd Jan draft updates roster_run_id without duplicating!
        jan_gen_2 = self._generate_run(jan_data, year=2027, month=1, name="10C Jan Target v2")
        jan_run_id_2 = jan_gen_2["roster_run_id"]

        self.db.expire_all()
        rows = self.db.query(RosterReplacementOffObligation).filter(
            RosterReplacementOffObligation.origin_roster_run_id == dec_run_id
        ).all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(int(rows[0].obligation_id), orig_ob_id)
        self.assertEqual(int(rows[0].roster_run_id), jan_run_id_2)
        self.assertTrue(rows[0].is_carried_over)

        quals = {"E001": {"P001"}, "E029": {"P001"}}
        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=dec_data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            # Selecting on old Dec run after carry-forward -> 409 OBLIGATION_CARRIED_TO_NEWER_RUN
            old_sel = self.client.post(
                f"/api/v1/rosters/runs/{dec_run_id}/replacement-offs/{orig_ob_id}/select",
                json={"selected_replacement_date": "2026-12-29"},
                headers=self.ops_headers,
            )
            self.assertEqual(old_sel.status_code, 409, old_sel.text)
            self.assertEqual(old_sel.json()["detail"]["code"], "OBLIGATION_CARRIED_TO_NEWER_RUN")

        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=jan_data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            # Resolve in Jan run on Sunday 2027-01-03 (closed/unscheduled, zero impact)
            jan_sel = self.client.post(
                f"/api/v1/rosters/runs/{jan_run_id_2}/replacement-offs/{orig_ob_id}/select",
                json={"selected_replacement_date": "2027-01-03", "resolution_notes": "Settled in Jan"},
                headers=self.ops_headers,
            )
            self.assertEqual(jan_sel.status_code, 200, jan_sel.text)
            self.assertEqual(jan_sel.json()["origin_roster_run_id"], dec_run_id)
            self.assertEqual(jan_sel.json()["obligation"]["status"], "RESOLVED")
            self.assertTrue(jan_sel.json()["is_valid"])
            self.assertTrue(jan_sel.json()["is_publishable"])

        # Both Dec and Jan show RESOLVED cleanly
        dec_list = self.client.get(
            f"/api/v1/rosters/runs/{dec_run_id}/replacement-offs",
            headers=self.ops_headers,
        )
        self.assertEqual(dec_list.status_code, 200, dec_list.text)
        self.assertEqual(dec_list.json()["items"][0]["status"], "RESOLVED")
        self.assertEqual(dec_list.json()["items"][0]["selected_replacement_date"], "2027-01-03")

        jan_detail = self.client.get(f"/api/v1/rosters/runs/{jan_run_id_2}", headers=self.ops_headers).json()
        self.assertEqual(jan_detail["summary"]["pending_replacement_offs_count"], 0)
        self.assertEqual(jan_detail["replacement_off_requirements"][0]["status"], "RESOLVED")
        self.assertEqual(jan_detail["replacement_off_requirements"][0]["obligation_id"], orig_ob_id)

        # Also verify Step 10B manual override on Jan run preserves RESOLVED DB obligation!
        first_jan_work = next(
            d["work_date"]
            for d in jan_detail["day_schedules"]
            if d["employee_id"] == "E001" and d["status"] == "WORK"
        )
        with patch("app.solver.override_service.load_scheduling_data", return_value=jan_data), patch(
            "app.solver.override_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            ov_resp = self.client.put(
                f"/api/v1/rosters/runs/{jan_run_id_2}/overrides",
                json={
                    "reason": "Step 10B edit while preserving Jan 3 resolved replacement off",
                    "edits": [
                        {
                            "edit_type": "DAY_STATUS",
                            "employee_id": "E001",
                            "work_date": first_jan_work,
                            "status": "WORK",
                            "shift_id": "SH001",
                            "assignments": [{"brand_id": "B001", "process_id": "P001"}],
                        }
                    ],
                },
                headers=self.ops_headers,
            )
            self.assertEqual(ov_resp.status_code, 200, ov_resp.text)
            self.assertEqual(ov_resp.json()["replacement_off_requirements"][0]["status"], "RESOLVED")
            self.assertEqual(ov_resp.json()["summary"]["pending_replacement_offs_count"], 0)
            self.assertNotEqual(jan_run_id, jan_run_id_2)

    # ------------------------------------------------------------------
    # 6. Published run, concurrent selection protection, FK restrict & backfill check
    # ------------------------------------------------------------------
    def test_06_published_run_concurrency_fk_restrict_and_notes_backfill_safety(self):
        data = _build_replacement_fixture(2026, 12, min_staff=0, max_staff=2, add_e029_backup=False)
        gen = self._generate_run(data, year=2026, month=12, name="10C Lock & Publish")
        run_id = gen["roster_run_id"]
        ob_id = int(
            self.db.query(RosterReplacementOffObligation)
            .filter(RosterReplacementOffObligation.roster_run_id == run_id)
            .one()
            .obligation_id
        )

        # FK ON DELETE RESTRICT prevents deleting parent roster_run while obligation exists
        with self.assertRaises(IntegrityError):
            self.db.execute(text("DELETE FROM roster_runs WHERE roster_run_id = :rid"), {"rid": run_id})
            self.db.commit()
        self.db.rollback()

        # Simulate concurrent requests with SELECT ... FOR UPDATE protection:
        # Exactly one succeeds (200) and the second sees RESOLVED (409).
        quals = {"E001": {"P001"}, "E029": {"P001"}}

        def _post_select(target_d: str):
            local_client = TestClient(app)
            return local_client.post(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                json={"selected_replacement_date": target_d},
                headers=self.ops_headers,
            )

        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_post_select, "2026-12-29")
                f2 = pool.submit(_post_select, "2026-12-30")
                r1, r2 = f1.result(), f2.result()

        statuses = sorted([r1.status_code, r2.status_code])
        self.assertEqual(statuses, [200, 409], f"Unexpected concurrent statuses: {r1.status_code} {r1.text} | {r2.status_code} {r2.text}")

        # Mark run PUBLISHED -> any further attempt rejected with 409 ROSTER_ALREADY_PUBLISHED
        run_row = self.db.get(RosterRun, run_id)
        run_row.status = "PUBLISHED"
        self.db.commit()

        with patch("app.solver.replacement_off_service.load_scheduling_data", return_value=data), patch(
            "app.solver.replacement_off_service._load_active_employee_qualifications",
            return_value=quals,
        ):
            pub_resp = self.client.post(
                f"/api/v1/rosters/runs/{run_id}/replacement-offs/{ob_id}/select",
                json={"selected_replacement_date": "2026-12-30"},
                headers=self.admin_headers,
            )
            self.assertEqual(pub_resp.status_code, 409)
            self.assertEqual(pub_resp.json()["detail"]["code"], "ROSTER_ALREADY_PUBLISHED")

        # Verify DB CHECK constraint rejects invalid status / resolution pair directly
        with self.assertRaises(IntegrityError):
            self.db.execute(
                text(
                    "UPDATE roster_replacement_off_obligations "
                    "SET status = 'RESOLVED', selected_replacement_date = NULL "
                    "WHERE obligation_id = :oid"
                ),
                {"oid": ob_id},
            )
            self.db.commit()
        self.db.rollback()

    def test_07_idempotent_backfill_logic_and_comp_offs_unchanged(self):
        """Verify 0006 idempotent JSON backfill logic safely inserts once and skips duplicates."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "mig0006",
            os.path.join(BACKEND_DIR, "alembic", "versions", "0006_add_replacement_offs.py"),
        )
        assert spec is not None and spec.loader is not None
        mig0006 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig0006)
        dec_data = _build_replacement_fixture(2026, 12, min_staff=1, max_staff=2, add_e029_backup=True)
        comp_offs_before = self.db.execute(text("SELECT COUNT(*) FROM comp_offs")).scalar()

        gen = self._generate_run(dec_data, year=2026, month=12, name="10C Backfill Verify")
        run_id = gen["roster_run_id"]
        # Remove DB obligation temporarily to simulate pre-0006 run having only JSON notes
        self.db.execute(
            text("DELETE FROM roster_replacement_off_obligations WHERE origin_roster_run_id = :rid"),
            {"rid": run_id},
        )
        self.db.commit()

        # Run the same idempotent WHERE NOT EXISTS SQL backfill used in migration 0006 twice
        conn = self.db.connection()
        mig0006._backfill_from_notes(conn)
        mig0006._backfill_from_notes(conn)
        self.db.commit()

        rows = (
            self.db.query(RosterReplacementOffObligation)
            .filter(RosterReplacementOffObligation.origin_roster_run_id == run_id)
            .all()
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].employee_id, "E001")
        self.assertEqual(rows[0].holiday_date, date(2026, 12, 25))
        self.assertEqual(rows[0].status, "PENDING_MANAGER_SELECTION")

        comp_offs_after = self.db.execute(text("SELECT COUNT(*) FROM comp_offs")).scalar()
        self.assertEqual(comp_offs_after, comp_offs_before)


if __name__ == "__main__":
    unittest.main()
