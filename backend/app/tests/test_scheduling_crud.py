import unittest
from datetime import date, time, timedelta
from decimal import Decimal
from fastapi.testclient import TestClient
from app.main import app
from app.core.security import create_access_token


class TestSchedulingCRUD(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        token = create_access_token(subject="admin", role="ADMIN")
        cls.auth_headers = {"Authorization": f"Bearer {token}"}
        ops_token = create_access_token(subject="ops_manager", role="OPERATIONS_MANAGER")
        cls.ops_headers = {"Authorization": f"Bearer {ops_token}"}

    # =========================================================================
    # 1. PROCESS WORKING RULES
    # =========================================================================
    def test_01_working_rules_crud_and_effective_dates(self):
        # 1. Read existing (80 rules)
        res = self.client.get("/api/v1/working-rules", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 80)

        # 2. Filter by brand B001 and process P001
        res = self.client.get("/api/v1/working-rules?brand_id=B001&process_id=P001", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        rules = res.json()
        self.assertTrue(len(rules) >= 1)
        self.assertEqual(rules[0]["brand_id"], "B001")
        self.assertEqual(rules[0]["process_id"], "P001")

        # 3. Create a temporary brand to test new working rule without overlapping existing seed rules
        brand_res = self.client.post("/api/v1/brands", json={
            "brand_code": "BRAND_TEST_WR",
            "brand_name": "Test Brand For Working Rules",
            "staffing_type": "SINGLE_PRIMARY"
        }, headers=self.auth_headers)
        self.assertEqual(brand_res.status_code, 201)
        test_brand_id = brand_res.json()["brand_id"]

        try:
            payload = {
                "brand_id": test_brand_id,
                "process_id": "P001",
                "monday": True,
                "tuesday": True,
                "wednesday": True,
                "thursday": True,
                "friday": True,
                "saturday": False,
                "sunday": False,
                "public_holiday_policy": "CLOSED",
                "effective_from": "2028-01-01",
                "effective_to": "2028-12-31",
                "is_active": True
            }
            res = self.client.post("/api/v1/working-rules", json=payload, headers=self.auth_headers)
            self.assertEqual(res.status_code, 201)
            created = res.json()
            self.assertTrue(created["working_rule_id"].startswith("WR"))
            rule_id = created["working_rule_id"]

            try:
                # 4. Overlap rejection test
                res_overlap = self.client.post("/api/v1/working-rules", json=payload, headers=self.auth_headers)
                self.assertEqual(res_overlap.status_code, 400)
                self.assertIn("overlaps", res_overlap.json()["detail"].lower())

                # 5. Target date filter test
                res_target = self.client.get(f"/api/v1/working-rules?brand_id={test_brand_id}&process_id=P001&target_date=2028-06-01", headers=self.auth_headers)
                self.assertEqual(res_target.status_code, 200)
                self.assertEqual(len(res_target.json()), 1)
                self.assertEqual(res_target.json()[0]["working_rule_id"], rule_id)

                # 6. Update rule
                res_up = self.client.put(f"/api/v1/working-rules/{rule_id}", json={"saturday": True, "public_holiday_policy": "WORK"}, headers=self.auth_headers)
                self.assertEqual(res_up.status_code, 200)
                self.assertTrue(res_up.json()["saturday"])
                self.assertEqual(res_up.json()["public_holiday_policy"], "WORK")
            finally:
                del_res = self.client.delete(f"/api/v1/working-rules/{rule_id}", headers=self.auth_headers)
                self.assertEqual(del_res.status_code, 200)
        finally:
            self.client.delete(f"/api/v1/brands/{test_brand_id}", headers=self.auth_headers)

    # =========================================================================
    # 2. COVERAGE REQUIREMENTS
    # =========================================================================
    def test_02_coverage_requirements_crud_and_validation(self):
        # 1. Read existing (80 rules)
        res = self.client.get("/api/v1/coverage-requirements", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 80)

        # 2. Invalid min > max validation
        invalid_payload = {
            "brand_id": "B001",
            "process_id": "P001",
            "minimum_staff": 5,
            "maximum_staff": 2,
            "required_hours_per_employee": 1.0,
            "effective_from": "2028-01-01"
        }
        res_inv = self.client.post("/api/v1/coverage-requirements", json=invalid_payload, headers=self.auth_headers)
        self.assertEqual(res_inv.status_code, 422)

        # 3. Create temporary brand for clean coverage requirement test
        brand_res = self.client.post("/api/v1/brands", json={
            "brand_code": "BRAND_TEST_CR",
            "brand_name": "Test Brand For Coverage Req",
            "staffing_type": "SINGLE_PRIMARY"
        }, headers=self.auth_headers)
        self.assertEqual(brand_res.status_code, 201)
        test_brand_id = brand_res.json()["brand_id"]

        try:
            valid_payload = {
                "brand_id": test_brand_id,
                "process_id": "P001",
                "minimum_staff": 2,
                "maximum_staff": 4,
                "required_hours_per_employee": 2.5,
                "effective_from": "2028-01-01",
                "effective_to": "2028-12-31"
            }
            res = self.client.post("/api/v1/coverage-requirements", json=valid_payload, headers=self.auth_headers)
            self.assertEqual(res.status_code, 201)
            created = res.json()
            req_id = created["coverage_requirement_id"]
            self.assertTrue(req_id.startswith("CR"))

            try:
                # 4. Read single
                res_single = self.client.get(f"/api/v1/coverage-requirements/{req_id}", headers=self.auth_headers)
                self.assertEqual(res_single.status_code, 200)
                self.assertEqual(res_single.json()["minimum_staff"], 2)
                self.assertEqual(res_single.json()["maximum_staff"], 4)

                # 5. Update
                res_up = self.client.put(f"/api/v1/coverage-requirements/{req_id}", json={"maximum_staff": 6}, headers=self.auth_headers)
                self.assertEqual(res_up.status_code, 200)
                self.assertEqual(res_up.json()["maximum_staff"], 6)
            finally:
                del_res = self.client.delete(f"/api/v1/coverage-requirements/{req_id}", headers=self.auth_headers)
                self.assertEqual(del_res.status_code, 200)
        finally:
            self.client.delete(f"/api/v1/brands/{test_brand_id}", headers=self.auth_headers)

    # =========================================================================
    # 3. PUBLIC HOLIDAYS
    # =========================================================================
    def test_03_public_holidays_crud_and_checks(self):
        # 1. Existing holidays (includes baseline Christmas, New Year's Day, Republic Day)
        res = self.client.get("/api/v1/holidays", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(len(res.json()), 3)

        # 2. Completeness endpoint check for 2026 IN-MH (has active holidays)
        res_comp = self.client.get("/api/v1/holidays/completeness?year=2026&region_code=IN-MH", headers=self.auth_headers)
        self.assertEqual(res_comp.status_code, 200)
        self.assertTrue(res_comp.json()["is_verified"])
        self.assertIsNone(res_comp.json()["warning_message"])

        # 3. Completeness check for unconfigured region/year
        res_empty = self.client.get("/api/v1/holidays/completeness?year=2030&region_code=IN-KA", headers=self.auth_headers)
        self.assertEqual(res_empty.status_code, 200)
        self.assertFalse(res_empty.json()["is_verified"])
        self.assertIsNotNone(res_empty.json()["warning_message"])

        # 4. Create new holiday
        payload = {
            "holiday_name": "Independence Day",
            "holiday_date": "2027-08-15",
            "region_code": "IN-MH",
            "is_active": True
        }
        res = self.client.post("/api/v1/holidays", json=payload, headers=self.auth_headers)
        self.assertEqual(res.status_code, 201)
        created = res.json()
        hol_id = created["holiday_id"]
        self.assertTrue(hol_id.startswith("H"))

        try:
            # 5. Duplicate rejection
            res_dup = self.client.post("/api/v1/holidays", json=payload, headers=self.auth_headers)
            self.assertEqual(res_dup.status_code, 400)

            # 6. Check brand process holiday logic
            res_chk = self.client.get("/api/v1/holidays/check-brand-process?check_date=2026-12-25&brand_id=B001&process_id=P001", headers=self.auth_headers)
            self.assertEqual(res_chk.status_code, 200)
            chk_data = res_chk.json()
            self.assertTrue(chk_data["is_holiday"])
            self.assertEqual(chk_data["holiday_name"], "Christmas")
            self.assertTrue(chk_data["can_operate"])
        finally:
            del_res = self.client.delete(f"/api/v1/holidays/{hol_id}", headers=self.auth_headers)
            self.assertEqual(del_res.status_code, 200)

    # =========================================================================
    # 4. WEEKLY-OFF POLICIES
    # =========================================================================
    def test_04_weekly_off_policies_and_days(self):
        # 1. Existing 30 policies
        res = self.client.get("/api/v1/weekly-off-policies", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 30)

        # 2. Get policy for E001
        res_e1 = self.client.get("/api/v1/weekly-off-policies?employee_id=E001", headers=self.auth_headers)
        self.assertEqual(res_e1.status_code, 200)
        pol = res_e1.json()[0]
        pol_id = pol["weekly_off_policy_id"]
        orig_type = pol["policy_type"]
        self.assertEqual(orig_type, "FLEXIBLE")

        # 3. Update E001 to FIXED with Sunday (6) and Monday (0)
        res_up = self.client.put(
            f"/api/v1/weekly-off-policies/{pol_id}",
            json={"policy_type": "FIXED", "offs_per_week": 2, "fixed_weekdays": [0, 6]},
            headers=self.auth_headers
        )
        self.assertEqual(res_up.status_code, 200)
        up_pol = res_up.json()
        self.assertEqual(up_pol["policy_type"], "FIXED")
        self.assertEqual(set(up_pol["fixed_weekdays"]), {0, 6})

        # 4. Revert E001 to FLEXIBLE (restores baseline)
        res_rev = self.client.put(
            f"/api/v1/weekly-off-policies/{pol_id}",
            json={"policy_type": "FLEXIBLE", "offs_per_week": 1, "fixed_weekdays": []},
            headers=self.auth_headers
        )
        self.assertEqual(res_rev.status_code, 200)
        self.assertEqual(res_rev.json()["policy_type"], "FLEXIBLE")
        self.assertEqual(res_rev.json()["fixed_weekdays"], [])

    # =========================================================================
    # 5. EMPLOYEE PREFERENCES
    # =========================================================================
    def test_05_employee_preferences_crud(self):
        # 1. Existing 30 preferences
        res = self.client.get("/api/v1/employee-preferences", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 30)

        # 2. Create new preference for E001 (preferred shift SH001, weight 80)
        payload = {
            "employee_id": "E001",
            "preference_type": "PREFERRED_SHIFT",
            "preferred_shift_id": "SH001",
            "weight": 80,
            "is_active": True
        }
        res = self.client.post("/api/v1/employee-preferences", json=payload, headers=self.auth_headers)
        self.assertEqual(res.status_code, 201)
        created = res.json()
        pref_id = created["preference_id"]
        self.assertTrue(pref_id.startswith("PRF"))

        try:
            # 3. Read single
            res_single = self.client.get(f"/api/v1/employee-preferences/{pref_id}", headers=self.auth_headers)
            self.assertEqual(res_single.status_code, 200)
            self.assertEqual(res_single.json()["weight"], 80)
            self.assertEqual(res_single.json()["shift_name"], "General Shift")

            # 4. Weight bounds validation (>100)
            res_inv = self.client.put(f"/api/v1/employee-preferences/{pref_id}", json={"weight": 150}, headers=self.auth_headers)
            self.assertEqual(res_inv.status_code, 422)
        finally:
            del_res = self.client.delete(f"/api/v1/employee-preferences/{pref_id}", headers=self.auth_headers)
            self.assertEqual(del_res.status_code, 200)

    # =========================================================================
    # 6. LEAVE REQUESTS
    # =========================================================================
    def test_06_leave_requests_lifecycle_and_approval(self):
        # 1. Existing leave requests (at least 2 baseline approved records LR001 & LR003)
        res = self.client.get("/api/v1/leave-requests", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(len(res.json()), 2)

        # 2. Date order validation
        inv_payload = {
            "employee_id": "E001",
            "start_date": "2027-05-10",
            "end_date": "2027-05-01",
            "leave_type": "PLANNED"
        }
        res_inv = self.client.post("/api/v1/leave-requests", json=inv_payload, headers=self.auth_headers)
        self.assertEqual(res_inv.status_code, 422)

        # 3. Create valid leave request
        payload = {
            "employee_id": "E001",
            "start_date": "2027-05-01",
            "end_date": "2027-05-03",
            "leave_type": "PLANNED",
            "reason": "Test personal leave"
        }
        res = self.client.post("/api/v1/leave-requests", json=payload, headers=self.auth_headers)
        self.assertEqual(res.status_code, 201)
        created = res.json()
        lr_id = created["leave_request_id"]
        self.assertEqual(created["status"], "PENDING")

        lr_id_2 = None
        try:
            # 4. Overlap rejection
            res_dup = self.client.post("/api/v1/leave-requests", json=payload, headers=self.auth_headers)
            self.assertEqual(res_dup.status_code, 400)
            self.assertIn("already has a", res_dup.json()["detail"].lower())

            # 5. Approve as ADMIN (preserves user ID, timestamp, snapshot)
            res_app = self.client.post(f"/api/v1/leave-requests/{lr_id}/approve", headers=self.auth_headers)
            self.assertEqual(res_app.status_code, 200)
            app_data = res_app.json()
            self.assertEqual(app_data["status"], "APPROVED")
            self.assertIsNotNone(app_data["approved_by_user_id"])
            self.assertIsNotNone(app_data["decided_at"])
            self.assertEqual(app_data["approver_username"], "admin")
            self.assertEqual(app_data["approver_role"], "ADMIN")
            self.assertIn("admin", app_data["approver_snapshot"])

            # 6. Attempting to decide an already decided request returns 400
            res_rej_again = self.client.post(f"/api/v1/leave-requests/{lr_id}/reject", json={"reason": "Peak operational period"}, headers=self.auth_headers)
            self.assertEqual(res_rej_again.status_code, 400)

            # 7. Reject workflow with separate pending request
            payload_2 = {
                "employee_id": "E001",
                "start_date": "2027-06-01",
                "end_date": "2027-06-03",
                "leave_type": "EMERGENCY",
                "reason": "Test emergency rejection"
            }
            res_2 = self.client.post("/api/v1/leave-requests", json=payload_2, headers=self.auth_headers)
            self.assertEqual(res_2.status_code, 201)
            lr_id_2 = res_2.json()["leave_request_id"]

            res_rej = self.client.post(f"/api/v1/leave-requests/{lr_id_2}/reject", json={"reason": "Peak operational period"}, headers=self.auth_headers)
            self.assertEqual(res_rej.status_code, 200)
            rej_data = res_rej.json()
            self.assertEqual(rej_data["status"], "REJECTED")
            self.assertIsNotNone(rej_data["approved_by_user_id"])
            self.assertIsNotNone(rej_data["decided_at"])
            self.assertEqual(rej_data["approver_username"], "admin")
            self.assertEqual(rej_data["approver_role"], "ADMIN")
            self.assertIn("admin", rej_data["approver_snapshot"])
        finally:
            if lr_id:
                del_res = self.client.delete(f"/api/v1/leave-requests/{lr_id}", headers=self.auth_headers)
                self.assertEqual(del_res.status_code, 200)
            if lr_id_2:
                del_res_2 = self.client.delete(f"/api/v1/leave-requests/{lr_id_2}", headers=self.auth_headers)
                self.assertEqual(del_res_2.status_code, 200)

    # =========================================================================
    # 7. EMPLOYEE AVAILABILITY
    # =========================================================================
    def test_07_employee_availability_crud(self):
        # 1. Existing 2 availability records
        res = self.client.get("/api/v1/availability", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 2)

        # 2. Create availability record
        payload = {
            "employee_id": "E001",
            "availability_date": "2027-06-15",
            "availability_status": "UNAVAILABLE",
            "reason": "Off-site leadership training",
            "source": "MANAGER"
        }
        res = self.client.post("/api/v1/availability", json=payload, headers=self.auth_headers)
        self.assertEqual(res.status_code, 201)
        created = res.json()
        av_id = created["availability_id"]
        self.assertTrue(av_id.startswith("AV"))

        try:
            # 3. Duplicate date rejection
            res_dup = self.client.post("/api/v1/availability", json=payload, headers=self.auth_headers)
            self.assertEqual(res_dup.status_code, 400)
            self.assertIn("already exists", res_dup.json()["detail"].lower())

            # 4. Update
            res_up = self.client.put(f"/api/v1/availability/{av_id}", json={"availability_status": "AVAILABLE"}, headers=self.auth_headers)
            self.assertEqual(res_up.status_code, 200)
            self.assertEqual(res_up.json()["availability_status"], "AVAILABLE")
        finally:
            del_res = self.client.delete(f"/api/v1/availability/{av_id}", headers=self.auth_headers)
            self.assertEqual(del_res.status_code, 200)

    # =========================================================================
    # 8. COMP-OFF MANAGEMENT
    # =========================================================================
    def test_08_comp_offs_lifecycle(self):
        # 1. Existing 1 comp-off
        res = self.client.get("/api/v1/comp-offs", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 1)

        # 2. Create comp-off
        payload = {
            "employee_id": "E001",
            "comp_off_date": "2027-07-20",
            "earned_date": "2027-07-10",
            "reason": "Extra shift during surge"
        }
        res = self.client.post("/api/v1/comp-offs", json=payload, headers=self.auth_headers)
        self.assertEqual(res.status_code, 201)
        created = res.json()
        co_id = created["comp_off_id"]
        self.assertEqual(created["status"], "PENDING")

        try:
            # 3. Approve comp-off
            res_app = self.client.post(f"/api/v1/comp-offs/{co_id}/approve", headers=self.auth_headers)
            self.assertEqual(res_app.status_code, 200)
            app_data = res_app.json()
            self.assertEqual(app_data["status"], "APPROVED")
            self.assertIsNotNone(app_data["approved_by_user_id"])
            self.assertIsNotNone(app_data["decided_at"])
            self.assertEqual(app_data["approver_username"], "admin")
            self.assertEqual(app_data["approver_role"], "ADMIN")
            self.assertIn("admin", app_data["approver_snapshot"])

            # 4. Attempting to approve/reject already decided comp-off returns 400
            res_dup_dec = self.client.post(f"/api/v1/comp-offs/{co_id}/approve", headers=self.auth_headers)
            self.assertEqual(res_dup_dec.status_code, 400)
        finally:
            del_res = self.client.delete(f"/api/v1/comp-offs/{co_id}", headers=self.auth_headers)
            self.assertEqual(del_res.status_code, 200)

    # =========================================================================
    # 9. SHIFT MANAGEMENT & OVERNIGHT SHIFTS
    # =========================================================================
    def test_09_shift_management_and_overnight_duration(self):
        # 1. Existing 3 shifts
        res = self.client.get("/api/v1/shifts", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 3)

        # 2. Create overnight night shift: 22:00 to 06:00 (span = 8 hrs, break = 30m, work = 7.5 hrs)
        night_payload = {
            "shift_code": "NIGHT_TEST",
            "shift_name": "Night Owl Shift",
            "start_time": "22:00:00",
            "end_time": "06:00:00",
            "break_minutes": 30,
            "is_active": True
        }
        res = self.client.post("/api/v1/shifts", json=night_payload, headers=self.auth_headers)
        self.assertEqual(res.status_code, 201)
        created = res.json()
        sh_id = created["shift_id"]
        self.assertTrue(created["is_overnight"])
        self.assertEqual(created["duration_minutes"], 480) # 8 hours
        self.assertEqual(float(created["work_duration_hours"]), 7.5) # 450 min / 60

        try:
            # 3. Toggle status
            res_tog = self.client.patch(f"/api/v1/shifts/{sh_id}/status?is_active=false", headers=self.auth_headers)
            self.assertEqual(res_tog.status_code, 200)
            self.assertFalse(res_tog.json()["is_active"])
        finally:
            del_res = self.client.delete(f"/api/v1/shifts/{sh_id}", headers=self.auth_headers)
            self.assertEqual(del_res.status_code, 200)

    # =========================================================================
    # 10. EMPLOYEE CAPACITY MANAGEMENT
    # =========================================================================
    def test_10_employee_capacity_crud_and_audit(self):
        # 1. Existing capacities
        res = self.client.get("/api/v1/employee-capacity", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(len(res.json()), 30)

        # 2. Capacity audit (all 30 active employees currently configured)
        res_audit = self.client.get("/api/v1/employee-capacity/audit", headers=self.auth_headers)
        self.assertEqual(res_audit.status_code, 200)
        self.assertEqual(res_audit.json()["missing_count"], 0)

        # 3. Create temporary employee to test capacity creation without overlap with existing E001
        emp_res = self.client.post("/api/v1/employees", json={
            "employee_code": "EMP_TEST_CAP",
            "first_name": "Capacity",
            "last_name": "Tester",
            "email": "capacity_test@datastraw.in"
        }, headers=self.auth_headers)
        self.assertEqual(emp_res.status_code, 201)
        test_emp_id = emp_res.json()["employee_id"]

        try:
            payload = {
                "employee_id": test_emp_id,
                "max_hours_per_day": 9.0,
                "max_hours_per_week": 45.0,
                "min_rest_hours_between_shifts": 12.0,
                "effective_from": "2029-01-01",
                "effective_to": "2029-12-31"
            }
            res = self.client.post("/api/v1/employee-capacity", json=payload, headers=self.auth_headers)
            self.assertEqual(res.status_code, 201)
            created = res.json()
            cap_id = created["capacity_id"]
            self.assertTrue(cap_id.startswith("CAP"))

            try:
                # 4. Overlap check
                res_ov = self.client.post("/api/v1/employee-capacity", json=payload, headers=self.auth_headers)
                self.assertEqual(res_ov.status_code, 400)
                self.assertIn("overlaps", res_ov.json()["detail"].lower())

                # 5. Filter by target date
                res_target = self.client.get(f"/api/v1/employee-capacity?employee_id={test_emp_id}&target_date=2029-06-01", headers=self.auth_headers)
                self.assertEqual(res_target.status_code, 200)
                self.assertEqual(len(res_target.json()), 1)
                self.assertEqual(res_target.json()[0]["capacity_id"], cap_id)
            finally:
                del_res = self.client.delete(f"/api/v1/employee-capacity/{cap_id}", headers=self.auth_headers)
                self.assertEqual(del_res.status_code, 200)
        finally:
            self.client.delete(f"/api/v1/employees/{test_emp_id}", headers=self.auth_headers)


if __name__ == "__main__":
    unittest.main()
