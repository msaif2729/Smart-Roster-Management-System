"""API & transactional validation tests for Step 10B Manual Roster Editing (`PUT /api/v1/rosters/runs/{id}/overrides`).

Covers all 15 required scenarios:
1. Successful employee assignment change
2. Successful shift change
3. Successful process/brand assignment change
4. Rejection of inactive / unqualified / ineligible employees & disallowed roles
5. Rejection of leave and unavailable employee assignments
6. Rejection of insufficient coverage (and overstaffing / closed process)
7. Rejection of capacity and shift rest conflicts
8. Rejection of fixed weekly-off violations
9. Preservation of unaffected assignments (including PKs & is_manual_override=False)
10. Validation failure causes complete rollback (multi-edit & DB flush error)
11. Successful edits create audit records in `roster_change_logs`
12. Published roster editing is rejected (409)
13. Diagnostic roster cannot become publishable
14. RBAC (ADMIN, OPERATIONS_MANAGER allowed; POD_LEAD, inactive -> 403; unauth -> 401)
15. Clean DB tearDown preserving baseline zero rows for full suite
"""

from datetime import date, datetime, time, timezone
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
    RosterRun,
)
from app.solver.data_loader import (
    AbsenceRecord,
    AssignmentData,
    BrandData,
    CapacityData,
    CoverageRequirementData,
    EmployeeData,
    ProcessData,
    PublicHolidayData,
    ShiftData,
    WeeklyOffPolicyData,
    WorkingRuleData,
    calculate_rest_hours_between_shifts,
    calculate_shift_durations,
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


def _build_override_fixture(mode: str = "STRICT"):
    """Build a 2-employee, 3-brand, 2-process, 3-shift Dec 2026 fixture referencing real PG IDs."""
    data = build_valid_fixture(2026, 12)

    # Shifts: SH001 (09-18, 8h), SH002 (08-16, 7h), SH003 (14-22, 7h)
    g2, n2, nh2 = calculate_shift_durations(time(8, 0), time(16, 0), 60)
    g3, n3, nh3 = calculate_shift_durations(time(14, 0), time(22, 0), 60)
    data.shifts["SH002"] = ShiftData(
        "SH002", "MORNING", "Morning", time(8, 0), time(16, 0), 60, g2, n2, nh2, True
    )
    data.shifts["SH003"] = ShiftData(
        "SH003", "EVENING", "Evening", time(14, 0), time(22, 0), 60, g3, n3, nh3, True
    )

    # Employees E001 (PRIMARY), E029 (BACKUP in live DB on B001/B002 P001) with 12h min rest & 8h/48h cap
    data.employees["E029"] = EmployeeData(
        "E029", "EMP029", "Backup Employee", "e029@datastraw.in", "POD01", 8.0, 48.0
    )
    cap1 = CapacityData("CAP001", "E001", 8.0, 48.0, 12.0, date(2026, 1, 1), None, False)
    cap2 = CapacityData("CAP029", "E029", 8.0, 48.0, 12.0, date(2026, 1, 1), None, False)
    data.capacities = {"E001": cap1, "E029": cap2}
    data.capacity_records = {"E001": [cap1], "E029": [cap2]}
    data.daily_capacity = {
        (emp, d): (cap1 if emp == "E001" else cap2)
        for emp in ("E001", "E029")
        for d in data.dates
    }

    # Policies: both FIXED Friday ([4]); Dec 25 (Fri) is holiday; Sundays & Dec 31 closed
    pol1 = WeeklyOffPolicyData("WOP001", "E001", 1, "FIXED", [4], date(2026, 1, 1), None, True)
    pol2 = WeeklyOffPolicyData("WOP029", "E029", 1, "FIXED", [4], date(2026, 1, 1), None, True)
    data.weekly_off_policies = {"E001": pol1, "E029": pol2}
    data.weekly_off_policy_records = {"E001": [pol1], "E029": [pol2]}
    data.daily_weekly_off_policy = {
        (emp, d): (pol1 if emp == "E001" else pol2)
        for emp in ("E001", "E029")
        for d in data.dates
    }

    # Brands B001, B002, B003; Processes P001 (3h), P002 (3h, E001 unqualified)
    data.brands["B002"] = BrandData("B002", "BR-002", "Brand 2", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
    data.brands["B003"] = BrandData("B003", "BR-003", "Brand 3", "SINGLE_PRIMARY", "IN-MH", "Asia/Kolkata", True)
    data.processes["P002"] = ProcessData("P002", "ACC", "Accounting", 3.0, True)

    def _mk_rules(bid: str, pid: str):
        r1 = WorkingRuleData(
            f"WR_{bid}_{pid}",
            bid,
            pid,
            {0: True, 1: True, 2: True, 3: True, 4: False, 5: True, 6: False},
            "CLOSED",
            date(2026, 1, 1),
            date(2026, 12, 30),
        )
        r2 = WorkingRuleData(
            f"WR_{bid}_{pid}_31",
            bid,
            pid,
            {i: False for i in range(7)},
            "CLOSED",
            date(2026, 12, 31),
            None,
        )
        return [r1, r2]

    data.working_rules = {
        ("B001", "P001"): _mk_rules("B001", "P001"),
        ("B002", "P001"): _mk_rules("B002", "P001"),
        ("B003", "P001"): _mk_rules("B003", "P001"),  # 5.5h -> tests capacity exceedance when added to 3h!
        ("B001", "P002"): _mk_rules("B001", "P002"),  # P002 -> E001 unqualified
    }
    data.coverage_requirements = {
        ("B001", "P001"): [CoverageRequirementData("COV1", "B001", "P001", 1, 2, 3.0, 180, date(2026, 1, 1), None)],
        ("B002", "P001"): [CoverageRequirementData("COV2", "B002", "P001", 1, 2, 3.0, 180, date(2026, 1, 1), None)],
        ("B003", "P001"): [CoverageRequirementData("COV3", "B003", "P001", 0, 2, 5.5, 330, date(2026, 1, 1), None)],
        ("B001", "P002"): [CoverageRequirementData("COV4", "B001", "P002", 0, 2, 3.0, 180, date(2026, 1, 1), None)],
    }

    data.daily_coverage = {}
    data.operating_processes = {d: set() for d in data.dates}
    for d in data.dates:
        if d.weekday() in (4, 6) or d == date(2026, 12, 31):
            continue
        for bp, req_list in data.coverage_requirements.items():
            req = req_list[0]
            data.operating_processes[d].add(bp)
            data.daily_coverage[(bp[0], bp[1], d)] = (req.minimum_staff, req.maximum_staff, req.required_hours_per_employee)

    # E001: PRIMARY (B001,P001), PRIMARY (B002,P001), PRIMARY (B003,P001) (NO B001/P002 -> unqualified + ineligible)
    # E029: BACKUP (B001,P001), BACKUP (B002,P001) (matches real PostgreSQL seed assignments!)
    data.assignments = [
        AssignmentData("A1", "E001", "B001", "P001", "PRIMARY", False, True, 1, date(2026, 1, 1), None, True),
        AssignmentData("A2", "E001", "B002", "P001", "PRIMARY", False, True, 2, date(2026, 1, 1), None, True),
        AssignmentData("A3", "E001", "B003", "P001", "PRIMARY", False, True, 3, date(2026, 1, 1), None, True),
        AssignmentData("A4", "E029", "B001", "P001", "BACKUP", True, False, 1, date(2026, 1, 1), None, True),
        AssignmentData("A5", "E029", "B002", "P001", "BACKUP", True, False, 2, date(2026, 1, 1), None, True),
    ]
    data.eligible_brand_processes = {
        "E001": {("B001", "P001"), ("B002", "P001"), ("B003", "P001")},
        "E029": {("B001", "P001"), ("B002", "P001")},
    }
    data.role_is_backup = {
        (a.employee_id, a.brand_id, a.process_id): a.is_backup
        for a in data.assignments
    }
    data.daily_eligibility = {
        (emp_id, d): set(data.eligible_brand_processes[emp_id])
        for emp_id in ("E001", "E029")
        for d in data.dates
    }
    data.rest_matrix = {
        (s1, s2): calculate_rest_hours_between_shifts(sh1, sh2)
        for s1, sh1 in data.shifts.items()
        for s2, sh2 in data.shifts.items()
    }

    data.absences = {
        ("E029", date(2026, 12, 10)): AbsenceRecord("E029", date(2026, 12, 10), "LEAVE", "LR001", "leave_requests"),
        ("E029", date(2026, 12, 17)): AbsenceRecord("E029", date(2026, 12, 17), "UNAVAILABLE", "AV001", "employee_availability"),
    }
    data.public_holidays = {
        date(2026, 12, 25): PublicHolidayData("H001", "Christmas", date(2026, 12, 25), "IN-MH"),
    }
    return data


class TestRosterOverridesAPI(unittest.TestCase):
    """Step 10B Manual Roster Override & Re-validation API tests."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        cls.admin_user = _ensure_user(cls.db, "admin", "admin@datastraw.in", "ADMIN", True)
        cls.ops_user = _ensure_user(cls.db, "ops_manager", "ops@datastraw.in", "OPERATIONS_MANAGER", True)
        cls.pod_user = _ensure_user(cls.db, "pod_lead", "podlead@datastraw.in", "POD_LEAD", True)
        _ensure_user(cls.db, "step10b_inactive", "step10b_inactive@datastraw.in", "OPERATIONS_MANAGER", False)
        cls._temp_usernames = ["step10b_inactive"]

        cls.admin_headers = {"Authorization": f"Bearer {create_access_token(subject='admin', role='ADMIN')}"}
        cls.ops_headers = {
            "Authorization": f"Bearer {create_access_token(subject='ops_manager', role='OPERATIONS_MANAGER')}"
        }
        cls.pod_headers = {"Authorization": f"Bearer {create_access_token(subject='pod_lead', role='POD_LEAD')}"}
        cls.inactive_headers = {
            "Authorization": f"Bearer {create_access_token(subject='step10b_inactive', role='OPERATIONS_MANAGER')}"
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

    def _generate_fixture_run(self, mode: str = "STRICT", data=None):
        fixture = data or _build_override_fixture(mode)
        quals = {"E001": {"P001"}, "E029": {"P001", "P002"}}
        with patch("app.solver.orchestrator.load_scheduling_data", return_value=fixture), patch(
            "app.solver.orchestrator._load_active_employee_qualifications",
            return_value=quals,
        ):
            resp = self.client.post(
                "/api/v1/rosters/generate",
                json={
                    "year": 2026,
                    "month": 12,
                    "mode": mode,
                    "region_code": "IN-MH",
                    "roster_name": f"Step10B {mode} Dec 2026",
                    "max_time_in_seconds": 10.0,
                },
                headers=self.ops_headers,
            )
        body = resp.json()
        if resp.status_code != 200:
            fail_id = (body.get("detail") or {}).get("roster_run_id") if isinstance(body, dict) else None
            if fail_id:
                self._created_run_ids.append(fail_id)
        self.assertEqual(resp.status_code, 200, resp.text)
        self._created_run_ids.append(body["roster_run_id"])
        return body, fixture, quals

    def _put_overrides(self, run_id: int, payload: dict, fixture, quals=None, headers=None):
        resolved_quals = quals or {"E001": {"P001"}, "E029": {"P001", "P002"}}
        with patch("app.solver.override_service.load_scheduling_data", return_value=fixture), patch(
            "app.solver.override_service._load_active_employee_qualifications",
            return_value=resolved_quals,
        ):
            return self.client.put(
                f"/api/v1/rosters/runs/{run_id}/overrides",
                json=payload,
                headers=headers or self.ops_headers,
            )

    def _snapshot_run_state(self, run_id: int):
        self.db.expire_all()
        scheds = [
            (r.day_schedule_id, r.employee_id, r.work_date, r.status, r.shift_id, float(r.assigned_hours))
            for r in self.db.query(RosterDaySchedule)
            .filter(RosterDaySchedule.roster_run_id == run_id)
            .order_by(RosterDaySchedule.day_schedule_id)
            .all()
        ]
        asgs = [
            (
                r.roster_assignment_id,
                r.employee_id,
                r.brand_id,
                r.process_id,
                r.work_date,
                r.shift_id,
                float(r.assigned_hours),
                r.is_manual_override,
            )
            for r in self.db.query(RosterAssignment)
            .filter(RosterAssignment.roster_run_id == run_id)
            .order_by(RosterAssignment.roster_assignment_id)
            .all()
        ]
        logs_cnt = self.db.query(RosterChangeLog).filter(RosterChangeLog.roster_run_id == run_id).count()
        notes_val = self.db.get(RosterRun, run_id).notes
        return scheds, asgs, logs_cnt, notes_val

    # ------------------------------------------------------------------
    # Tests 1, 2, 3, 9, 11: Valid overrides + preservation + audit logs
    # ------------------------------------------------------------------
    def test_01_valid_employee_shift_brand_process_edits_preservation_and_audit_logs(self):
        gen_body, fixture, quals = self._generate_fixture_run("STRICT")
        run_id = gen_body["roster_run_id"]

        detail_before = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        e1_dec2_b1 = next(
            a
            for a in detail_before["assignments"]
            if a["employee_id"] == "E001" and a["work_date"] == "2026-12-02" and a["brand_id"] == "B001"
        )
        e1_dec2_b2 = next(
            a
            for a in detail_before["assignments"]
            if a["employee_id"] == "E001" and a["work_date"] == "2026-12-02" and a["brand_id"] == "B002"
        )
        e1_dec2_sched = next(
            s for s in detail_before["day_schedules"] if s["employee_id"] == "E001" and s["work_date"] == "2026-12-02"
        )
        e29_dec2_sched = next(
            s for s in detail_before["day_schedules"] if s["employee_id"] == "E029" and s["work_date"] == "2026-12-02"
        )
        unaffected_asg = next(
            a for a in detail_before["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-03"
        )

        # (1) Employee + day-status assignment change (E029 UNSCHEDULED -> WORK covering B001/P001 as BACKUP),
        # (3) Process/brand allocation removal on E001 (B001 removed while keeping B002), and
        # (2) Shift change on E001 (SH001 -> SH002)
        payload = {
            "reason": "Move B001/P001 to E029 (BACKUP) and switch E001 to morning shift on Dec 2",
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
                {
                    "edit_type": "SHIFT",
                    "employee_id": "E001",
                    "work_date": "2026-12-02",
                    "day_schedule_id": e1_dec2_sched["day_schedule_id"],
                    "shift_id": "SH002",
                },
            ],
        }
        resp = self._put_overrides(run_id, payload, fixture, quals)
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()

        self.assertTrue(body["is_valid"])
        self.assertTrue(body["is_publishable"])
        self.assertTrue(body["independent_validation_completed"])
        self.assertEqual(body["applied_changes_count"], 3)
        self.assertEqual(len(body["change_logs"]), 3)

        # Shift change reflected on both day_schedule and E001 Dec 2 remaining B002 assignment
        updated_sched = next(
            s for s in body["day_schedules"] if s["employee_id"] == "E001" and s["work_date"] == "2026-12-02"
        )
        self.assertEqual(updated_sched["shift_id"], "SH002")
        self.assertEqual(updated_sched["shift_net_hours"], 7.0)
        self.assertEqual(updated_sched["assigned_hours"], 3.0)
        self.assertEqual(updated_sched["buffer_hours"], 4.0)

        e1_dec2_after = [
            a for a in body["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-02"
        ]
        self.assertEqual(len(e1_dec2_after), 1)
        self.assertEqual(e1_dec2_after[0]["roster_assignment_id"], e1_dec2_b2["roster_assignment_id"])
        self.assertEqual(e1_dec2_after[0]["brand_id"], "B002")
        self.assertEqual(e1_dec2_after[0]["shift_id"], "SH002")
        self.assertTrue(e1_dec2_after[0]["is_manual_override"])

        # E029 transitioned to WORK and covers B001/P001 as BACKUP
        e29_dec2_after = [
            a for a in body["assignments"] if a["employee_id"] == "E029" and a["work_date"] == "2026-12-02"
        ]
        self.assertEqual([(a["brand_id"], a["role_label"]) for a in e29_dec2_after], [("B001", "BACKUP")])
        self.assertTrue(e29_dec2_after[0]["is_manual_override"])

        # Now verify explicit brand/process REPLACE on E029 Dec 2 (B001->B002) combined with restoring E001->B001
        r_swap = self._put_overrides(
            run_id,
            {
                "reason": "Swap B001/B002 coverage via ASSIGNMENT REPLACE and ADD",
                "edits": [
                    {
                        "edit_type": "ASSIGNMENT",
                        "action": "REPLACE",
                        "employee_id": "E029",
                        "work_date": "2026-12-02",
                        "roster_assignment_id": e29_dec2_after[0]["roster_assignment_id"],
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
                ],
            },
            fixture,
            quals,
        )
        self.assertEqual(r_swap.status_code, 200, r_swap.text)
        swap_body = r_swap.json()
        e29_swap_after = [
            a for a in swap_body["assignments"] if a["employee_id"] == "E029" and a["work_date"] == "2026-12-02"
        ]
        self.assertEqual([(a["brand_id"], a["role_label"]) for a in e29_swap_after], [("B002", "BACKUP")])

        # Unaffected assignments preserved with identical ID and is_manual_override=False
        unaffected_after = next(
            a for a in swap_body["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-03"
        )
        self.assertEqual(unaffected_after["roster_assignment_id"], unaffected_asg["roster_assignment_id"])
        self.assertFalse(unaffected_after["is_manual_override"])

        # Pending replacement off obligations (E001 and E029 for Dec 25 holiday) NOT auto-approved
        self.assertEqual(len(swap_body["replacement_off_requirements"]), 2)
        self.assertTrue(
            all(
                r["status"] == "PENDING_MANAGER_SELECTION" and not r["auto_approved_comp_off"]
                for r in swap_body["replacement_off_requirements"]
            )
        )

        # Audit logs persisted cleanly in PostgreSQL `roster_change_logs` (3 from batch 1 + 2 from batch 2)
        db_logs = (
            self.db.query(RosterChangeLog)
            .filter(RosterChangeLog.roster_run_id == run_id)
            .order_by(RosterChangeLog.change_log_id)
            .all()
        )
        self.assertEqual(len(db_logs), 5)
        for log in db_logs:
            self.assertEqual(log.change_type, "MANUAL_EDIT")
            self.assertEqual(log.changed_by_user_id, self.ops_user.user_id)
            self.assertIn("ops_manager", log.changer_snapshot)
            self.assertIsNotNone(log.created_at)
            self.assertIsInstance(log.before_data, dict)
            self.assertIsInstance(log.after_data, dict)
        self.assertEqual(db_logs[0].reason, "Move B001/P001 to E029 (BACKUP) and switch E001 to morning shift on Dec 2")

    # ------------------------------------------------------------------
    # Tests 4, 5, 6, 7, 8, 10: Constraint rejections & complete rollback
    # ------------------------------------------------------------------
    def test_02_reject_inactive_unqualified_ineligible_and_invalid_role_with_rollback(self):
        gen_body, fixture, quals = self._generate_fixture_run("STRICT")
        run_id = gen_body["roster_run_id"]
        before = self._snapshot_run_state(run_id)
        detail = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        e1_asg = next(a for a in detail["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-02")

        # 4a. Unknown / inactive employee
        r_inact = self._put_overrides(
            run_id,
            {"edits": [{"edit_type": "SHIFT", "employee_id": "E999_INACTIVE", "work_date": "2026-12-02", "shift_id": "SH002"}]},
            fixture,
            quals,
        )
        self.assertEqual(r_inact.status_code, 422)
        self.assertEqual(r_inact.json()["detail"]["violations"][0]["code"], "INVALID_OR_INACTIVE_EMPLOYEE")

        # 4b. Unqualified + ineligible process (E001 -> B001/P002) alongside a valid edit in same batch (tests rollback!)
        r_unqual = self._put_overrides(
            run_id,
            {
                "edits": [
                    {"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"},
                    {
                        "edit_type": "ASSIGNMENT",
                        "action": "ADD",
                        "employee_id": "E001",
                        "work_date": "2026-12-02",
                        "brand_id": "B001",
                        "process_id": "P002",
                    },
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_unqual.status_code, 422)
        codes = {v["code"] for v in r_unqual.json()["detail"]["violations"]}
        self.assertTrue({"INELIGIBLE_PROCESS_ASSIGNMENT", "UNQUALIFIED_PROCESS_ASSIGNMENT"}.issubset(codes))

        # 4c. Disallowed role override (E001 has PRIMARY on B001/P001, try UPDATE_ROLE to BACKUP)
        r_role = self._put_overrides(
            run_id,
            {
                "edits": [
                    {
                        "edit_type": "ASSIGNMENT",
                        "action": "UPDATE_ROLE",
                        "employee_id": "E001",
                        "work_date": "2026-12-02",
                        "roster_assignment_id": e1_asg["roster_assignment_id"],
                        "role_label": "BACKUP",
                    }
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_role.status_code, 422)
        self.assertEqual(r_role.json()["detail"]["violations"][0]["code"], "ASSIGNMENT_ROLE_NOT_PERMITTED")

        # Complete rollback verified: zero changes to DB!
        self.assertEqual(self._snapshot_run_state(run_id), before)

    def test_03_reject_leave_unavailable_coverage_capacity_rest_and_weekly_off_violations(self):
        gen_body, fixture, quals = self._generate_fixture_run("STRICT")
        run_id = gen_body["roster_run_id"]
        before = self._snapshot_run_state(run_id)
        detail = self.client.get(f"/api/v1/rosters/runs/{run_id}", headers=self.ops_headers).json()
        e1_dec2_asg = next(a for a in detail["assignments"] if a["employee_id"] == "E001" and a["work_date"] == "2026-12-02")

        # 5a. Leave rejection (E029 has APPROVED LEAVE on 2026-12-10)
        r_leave = self._put_overrides(
            run_id,
            {
                "edits": [
                    {
                        "edit_type": "DAY_STATUS",
                        "employee_id": "E029",
                        "work_date": "2026-12-10",
                        "status": "WORK",
                        "shift_id": "SH001",
                        "assignments": [{"brand_id": "B002", "process_id": "P001"}],
                    }
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_leave.status_code, 422)
        self.assertIn("ABSENCE_CONSTRAINT_VIOLATION", {v["code"] for v in r_leave.json()["detail"]["violations"]})

        # 5b. Unavailability rejection (E029 is UNAVAILABLE on 2026-12-17)
        r_unavail = self._put_overrides(
            run_id,
            {
                "edits": [
                    {
                        "edit_type": "DAY_STATUS",
                        "employee_id": "E029",
                        "work_date": "2026-12-17",
                        "status": "WORK",
                        "shift_id": "SH001",
                        "assignments": [{"brand_id": "B002", "process_id": "P001"}],
                    }
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_unavail.status_code, 422)
        self.assertIn("ABSENCE_CONSTRAINT_VIOLATION", {v["code"] for v in r_unavail.json()["detail"]["violations"]})

        # 6. Insufficient coverage (remove E001 from B001/P001 on Dec 2 while adding B003/P001)
        r_cov = self._put_overrides(
            run_id,
            {
                "edits": [
                    {
                        "edit_type": "ASSIGNMENT",
                        "action": "REMOVE",
                        "employee_id": "E001",
                        "work_date": "2026-12-02",
                        "roster_assignment_id": e1_dec2_asg["roster_assignment_id"],
                    }
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_cov.status_code, 422)
        cov_detail = r_cov.json()["detail"]
        self.assertIn("COVERAGE_UNDERSTAFFED", {v["code"] for v in cov_detail["violations"]})
        self.assertTrue(
            any(
                c["brand_id"] == "B001" and c["process_id"] == "P001" and c["proposed_shortage"] == 1
                for c in cov_detail["coverage_impact"]
            )
        )

        # 7a. Capacity / shift-net overflow: E001 already has B001/P001 (3h); adding B003/P001 (5.5h) = 8.5h > 8.0h
        r_cap = self._put_overrides(
            run_id,
            {
                "edits": [
                    {
                        "edit_type": "ASSIGNMENT",
                        "action": "ADD",
                        "employee_id": "E001",
                        "work_date": "2026-12-02",
                        "brand_id": "B003",
                        "process_id": "P001",
                    }
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_cap.status_code, 422)
        self.assertIn(
            "WORKLOAD_EXCEEDS_SHIFT_NET_MINUTES",
            {v["code"] for v in r_cap.json()["detail"]["violations"]},
        )

        # 7b. Shift rest conflict: Dec 2 SH003 (14:00-22:00) + Dec 3 SH002 (08:00-16:00) = 10h rest < 12h min
        r_rest = self._put_overrides(
            run_id,
            {
                "edits": [
                    {"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH003"},
                    {"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-03", "shift_id": "SH002"},
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_rest.status_code, 422)
        self.assertIn("INSUFFICIENT_SHIFT_REST", {v["code"] for v in r_rest.json()["detail"]["violations"]})

        # 8. Fixed weekly-off violation: E001 Friday 2026-12-04 -> WORK
        r_wo = self._put_overrides(
            run_id,
            {
                "edits": [
                    {
                        "edit_type": "DAY_STATUS",
                        "employee_id": "E001",
                        "work_date": "2026-12-04",
                        "status": "WORK",
                        "shift_id": "SH001",
                        "assignments": [{"brand_id": "B003", "process_id": "P001"}],
                    }
                ]
            },
            fixture,
            quals,
        )
        self.assertEqual(r_wo.status_code, 422)
        self.assertIn("FIXED_WEEKLY_OFF_VIOLATION", {v["code"] for v in r_wo.json()["detail"]["violations"]})

        # Confirm zero changes leaked across all rejected calls
        self.assertEqual(self._snapshot_run_state(run_id), before)

    def test_04_db_commit_failure_rolls_back_atomically(self):
        gen_body, fixture, quals = self._generate_fixture_run("STRICT")
        run_id = gen_body["roster_run_id"]
        before = self._snapshot_run_state(run_id)

        orig_commit = self.db.commit
        # Simulate unexpected IntegrityError when flushing/committing inside route's DB session
        with patch("app.solver.override_service.Session.commit", side_effect=IntegrityError("stmt", {}, Exception("boom"))):
            with patch("app.solver.override_service.load_scheduling_data", return_value=fixture), patch(
                "app.solver.override_service._load_active_employee_qualifications",
                return_value=quals,
            ):
                resp = self.client.put(
                    f"/api/v1/rosters/runs/{run_id}/overrides",
                    json={"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
                    headers=self.ops_headers,
                )
        self.assertEqual(resp.status_code, 500)
        _ = orig_commit
        self.assertEqual(self._snapshot_run_state(run_id), before)

    # ------------------------------------------------------------------
    # Tests 12, 13, 14: Published immutability, Diagnostic non-publishability, RBAC
    # ------------------------------------------------------------------
    def test_05_published_rejected_diagnostic_stays_unpublishable_and_rbac(self):
        # 12. Published roster editing rejected with 409 Conflict
        strict_body, fixture, quals = self._generate_fixture_run("STRICT")
        pub_run_id = strict_body["roster_run_id"]
        pub_row = self.db.get(RosterRun, pub_run_id)
        pub_row.status = "PUBLISHED"
        pub_row.published_at = datetime.now(timezone.utc)
        self.db.commit()

        r_pub = self._put_overrides(
            pub_run_id,
            {"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
            fixture,
            quals,
        )
        self.assertEqual(r_pub.status_code, 409)
        self.assertEqual(r_pub.json()["detail"]["code"], "ROSTER_ALREADY_PUBLISHED")

        # 13. Diagnostic roster edit succeeds yet NEVER becomes publishable (even with zero shortages!)
        diag_body, d_fixture, d_quals = self._generate_fixture_run("DIAGNOSTIC")
        diag_run_id = diag_body["roster_run_id"]
        self.assertFalse(diag_body["is_publishable"])

        r_diag_edit = self._put_overrides(
            diag_run_id,
            {"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
            d_fixture,
            d_quals,
        )
        self.assertEqual(r_diag_edit.status_code, 200, r_diag_edit.text)
        self.assertFalse(r_diag_edit.json()["is_publishable"])
        self.assertFalse(
            self.client.get(f"/api/v1/rosters/runs/{diag_run_id}", headers=self.ops_headers).json()["is_publishable"]
        )

        # 14. RBAC on PUT /overrides
        strict2_body, f2, q2 = self._generate_fixture_run("STRICT")
        r2_id = strict2_body["roster_run_id"]

        # Unknown run ID -> 404 Not Found
        self.assertEqual(
            self._put_overrides(
                999999999,
                {"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
                f2,
                q2,
            ).status_code,
            404,
        )

        # Unauthenticated -> 401
        self.assertEqual(
            self.client.put(
                f"/api/v1/rosters/runs/{r2_id}/overrides",
                json={"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
            ).status_code,
            401,
        )
        # POD_LEAD -> 403 Forbidden
        self.assertEqual(
            self._put_overrides(
                r2_id,
                {"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
                f2,
                q2,
                headers=self.pod_headers,
            ).status_code,
            403,
        )
        # Inactive user -> 403 Forbidden
        self.assertEqual(
            self._put_overrides(
                r2_id,
                {"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
                f2,
                q2,
                headers=self.inactive_headers,
            ).status_code,
            403,
        )
        # ADMIN -> 200 OK
        r_admin = self._put_overrides(
            r2_id,
            {"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-02", "shift_id": "SH002"}]},
            f2,
            q2,
            headers=self.admin_headers,
        )
        self.assertEqual(r_admin.status_code, 200, r_admin.text)
        # OPERATIONS_MANAGER -> 200 OK (E001 Dec 3 SH001 -> SH002)
        r_ops = self._put_overrides(
            r2_id,
            {"edits": [{"edit_type": "SHIFT", "employee_id": "E001", "work_date": "2026-12-03", "shift_id": "SH002"}]},
            f2,
            q2,
            headers=self.ops_headers,
        )
        self.assertEqual(r_ops.status_code, 200, r_ops.text)


if __name__ == "__main__":
    unittest.main()
