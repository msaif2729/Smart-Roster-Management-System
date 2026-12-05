import unittest
from fastapi.testclient import TestClient
from datetime import timedelta
from app.main import app
from app.db.session import SessionLocal
from app.models.auth import AppUser
from app.models.master import Employee, Pod, Brand, Process, EmployeeAssignment, EmployeeQualification
from app.core.security import hash_password, create_access_token
from app.core.config import settings


class TestRBACSecurity(unittest.TestCase):
    """
    Comprehensive Security and RBAC Test Suite for Module 1.
    Tests:
    1. Unauthenticated requests to all 19 write endpoints -> 401
    2. POD_LEAD requests to all 19 write endpoints -> 403
    3. OPERATIONS_MANAGER write operations -> 200/201
    4. OPERATIONS_MANAGER user administration -> 403
    5. ADMIN operations -> 200/201 across master data and user administration
    6. Inactive user token rejection -> 403
    7. Invalid / Expired JWT rejection -> 401
    8. Privilege escalation attempts -> 403
    9. Admin self-deactivation/self-deletion prevention -> 400
    10. Token-protected bootstrap admin endpoint -> 403 / 400
    """

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()

        # Create or ensure test users for each role
        # 1. Admin user (existing or created)
        cls.admin_user = cls.db.query(AppUser).filter(AppUser.role == "ADMIN").first()
        if not cls.admin_user:
            cls.admin_user = AppUser(
                username="test_admin",
                email="test_admin@datastraw.in",
                hashed_password=hash_password("AdminSecure@123"),
                role="ADMIN",
                is_active=True,
            )
            cls.db.add(cls.admin_user)
            cls.db.commit()
            cls.db.refresh(cls.admin_user)

        # 2. Operations Manager user
        cls.ops_user = cls.db.query(AppUser).filter(AppUser.username == "test_ops_manager").first()
        if not cls.ops_user:
            cls.ops_user = AppUser(
                username="test_ops_manager",
                email="test_ops@datastraw.in",
                hashed_password=hash_password("OpsManager@123"),
                role="OPERATIONS_MANAGER",
                is_active=True,
            )
            cls.db.add(cls.ops_user)
            cls.db.commit()
            cls.db.refresh(cls.ops_user)

        # 3. Pod Lead user
        cls.pod_lead_user = cls.db.query(AppUser).filter(AppUser.username == "test_pod_lead").first()
        if not cls.pod_lead_user:
            cls.pod_lead_user = AppUser(
                username="test_pod_lead",
                email="test_pod_lead@datastraw.in",
                hashed_password=hash_password("PodLead@123"),
                role="POD_LEAD",
                is_active=True,
            )
            cls.db.add(cls.pod_lead_user)
            cls.db.commit()
            cls.db.refresh(cls.pod_lead_user)

        # 4. Inactive user
        cls.inactive_user = cls.db.query(AppUser).filter(AppUser.username == "test_inactive_user").first()
        if not cls.inactive_user:
            cls.inactive_user = AppUser(
                username="test_inactive_user",
                email="test_inactive@datastraw.in",
                hashed_password=hash_password("Inactive@123"),
                role="OPERATIONS_MANAGER",
                is_active=False,
            )
            cls.db.add(cls.inactive_user)
            cls.db.commit()
            cls.db.refresh(cls.inactive_user)

        # Generate tokens
        cls.admin_token = create_access_token(subject=cls.admin_user.username, role="ADMIN")
        cls.ops_token = create_access_token(subject=cls.ops_user.username, role="OPERATIONS_MANAGER")
        cls.pod_lead_token = create_access_token(subject=cls.pod_lead_user.username, role="POD_LEAD")
        cls.inactive_token = create_access_token(subject=cls.inactive_user.username, role="OPERATIONS_MANAGER")

        cls.admin_headers = {"Authorization": f"Bearer {cls.admin_token}"}
        cls.ops_headers = {"Authorization": f"Bearer {cls.ops_token}"}
        cls.pod_lead_headers = {"Authorization": f"Bearer {cls.pod_lead_token}"}
        cls.inactive_headers = {"Authorization": f"Bearer {cls.inactive_token}"}

    @classmethod
    def tearDownClass(cls):
        # Clean up test users created specifically for testing
        cls.db.query(AppUser).filter(
            AppUser.username.in_(["test_ops_manager", "test_pod_lead", "test_inactive_user"])
        ).delete(synchronize_session=False)
        cls.db.commit()
        cls.db.close()

    # =========================================================================
    # 1. UNAUTHENTICATED REQUESTS -> HTTP 401 UNAUTHORIZED
    # =========================================================================

    def test_unauthenticated_requests_return_401(self):
        """
        Verify that all 19 Module 1 write endpoints reject unauthenticated requests with HTTP 401.
        """
        endpoints = [
            # Employees (4)
            ("POST", "/api/v1/employees", {"employee_code": "E-UNAUTH", "first_name": "Test", "email": "unauth@test.com"}),
            ("PUT", "/api/v1/employees/E001", {"first_name": "Updated"}),
            ("PATCH", "/api/v1/employees/E001/status?status_val=INACTIVE", None),
            ("DELETE", "/api/v1/employees/E999", None),

            # Pods (3)
            ("POST", "/api/v1/pods", {"pod_code": "POD-UNAUTH", "pod_name": "Test Pod"}),
            ("PUT", "/api/v1/pods/POD01", {"pod_name": "Updated"}),
            ("DELETE", "/api/v1/pods/POD99", None),

            # Brands (4)
            ("POST", "/api/v1/brands", {"brand_code": "BRD-UNAUTH", "brand_name": "Test Brand", "staffing_type": "SINGLE_PRIMARY"}),
            ("PUT", "/api/v1/brands/B001", {"brand_name": "Updated"}),
            ("PATCH", "/api/v1/brands/B001/status?active=false", None),
            ("DELETE", "/api/v1/brands/B999", None),

            # Processes (4)
            ("POST", "/api/v1/processes", {"process_code": "P-UNAUTH", "process_name": "Test Process", "default_daily_hours": 1.0}),
            ("PUT", "/api/v1/processes/P001", {"process_name": "Updated"}),
            ("PATCH", "/api/v1/processes/P001/status?active=false", None),
            ("DELETE", "/api/v1/processes/P999", None),

            # Assignments & Qualifications (4)
            ("POST", "/api/v1/assignments", {"employee_id": "E001", "brand_id": "B001", "process_id": "P001", "assignment_type": "PRIMARY", "priority": 1, "valid_from": "2026-01-01"}),
            ("PUT", "/api/v1/assignments/ASG0001", {"priority": 2}),
            ("DELETE", "/api/v1/assignments/ASG9999", None),
            ("POST", "/api/v1/qualifications", {"employee_id": "E001", "process_id": "P001", "proficiency_level": "BEGINNER"}),
            ("PUT", "/api/v1/qualifications/Q001", {"proficiency_level": "ADVANCED"}),
            ("DELETE", "/api/v1/qualifications/Q999", None),
        ]

        for method, path, payload in endpoints:
            with self.subTest(endpoint=f"{method} {path}"):
                if method == "POST":
                    res = self.client.post(path, json=payload)
                elif method == "PUT":
                    res = self.client.put(path, json=payload)
                elif method == "PATCH":
                    res = self.client.patch(path, json=payload)
                elif method == "DELETE":
                    res = self.client.delete(path)
                self.assertEqual(res.status_code, 401, f"Failed on {method} {path}: expected 401 got {res.status_code}")

    # =========================================================================
    # 2. POD_LEAD WRITE REQUESTS -> HTTP 403 FORBIDDEN
    # =========================================================================

    def test_pod_lead_write_requests_return_403(self):
        """
        Verify that all 19 Module 1 write endpoints reject POD_LEAD requests with HTTP 403.
        """
        endpoints = [
            # Employees (4)
            ("POST", "/api/v1/employees", {"employee_code": "E-PODLEAD", "first_name": "Test", "email": "podlead@test.com"}),
            ("PUT", "/api/v1/employees/E001", {"first_name": "Updated"}),
            ("PATCH", "/api/v1/employees/E001/status?status_val=INACTIVE", None),
            ("DELETE", "/api/v1/employees/E999", None),

            # Pods (3)
            ("POST", "/api/v1/pods", {"pod_code": "POD-PODLEAD", "pod_name": "Test Pod"}),
            ("PUT", "/api/v1/pods/POD01", {"pod_name": "Updated"}),
            ("DELETE", "/api/v1/pods/POD99", None),

            # Brands (4)
            ("POST", "/api/v1/brands", {"brand_code": "BRD-PODLEAD", "brand_name": "Test Brand", "staffing_type": "SINGLE_PRIMARY"}),
            ("PUT", "/api/v1/brands/B001", {"brand_name": "Updated"}),
            ("PATCH", "/api/v1/brands/B001/status?active=false", None),
            ("DELETE", "/api/v1/brands/B999", None),

            # Processes (4)
            ("POST", "/api/v1/processes", {"process_code": "P-PODLEAD", "process_name": "Test Process", "default_daily_hours": 1.0}),
            ("PUT", "/api/v1/processes/P001", {"process_name": "Updated"}),
            ("PATCH", "/api/v1/processes/P001/status?active=false", None),
            ("DELETE", "/api/v1/processes/P999", None),

            # Assignments & Qualifications (4)
            ("POST", "/api/v1/assignments", {"employee_id": "E001", "brand_id": "B001", "process_id": "P001", "assignment_type": "PRIMARY", "priority": 1, "valid_from": "2026-01-01"}),
            ("PUT", "/api/v1/assignments/ASG0001", {"priority": 2}),
            ("DELETE", "/api/v1/assignments/ASG9999", None),
            ("POST", "/api/v1/qualifications", {"employee_id": "E001", "process_id": "P001", "proficiency_level": "BEGINNER"}),
            ("PUT", "/api/v1/qualifications/Q001", {"proficiency_level": "ADVANCED"}),
            ("DELETE", "/api/v1/qualifications/Q999", None),
        ]

        for method, path, payload in endpoints:
            with self.subTest(endpoint=f"{method} {path}"):
                if method == "POST":
                    res = self.client.post(path, json=payload, headers=self.pod_lead_headers)
                elif method == "PUT":
                    res = self.client.put(path, json=payload, headers=self.pod_lead_headers)
                elif method == "PATCH":
                    res = self.client.patch(path, json=payload, headers=self.pod_lead_headers)
                elif method == "DELETE":
                    res = self.client.delete(path, headers=self.pod_lead_headers)
                self.assertEqual(res.status_code, 403, f"Failed on {method} {path}: expected 403 got {res.status_code}")

    def test_pod_lead_cannot_login_or_access_any_endpoints(self):
        """
        Verify that legacy POD_LEAD accounts cannot authenticate via /auth/login
        and cannot access /auth/me or any read endpoints (HTTP 403).
        Also verify ADMIN and OPERATIONS_MANAGER can access read endpoints (HTTP 200).
        """
        res_pod_login = self.client.post(
            "/api/v1/auth/login",
            json={"username": "test_pod_lead", "password": "PodLead@123"},
        )
        self.assertEqual(res_pod_login.status_code, 403)
        self.assertIn("no longer supported", res_pod_login.json()["detail"].lower())

        res_pod_me = self.client.get("/api/v1/auth/me", headers=self.pod_lead_headers)
        self.assertEqual(res_pod_me.status_code, 403)

        for read_path in [
            "/api/v1/employees",
            "/api/v1/employees/E001",
            "/api/v1/pods",
            "/api/v1/brands",
            "/api/v1/processes",
            "/api/v1/assignments",
            "/api/v1/qualifications",
        ]:
            res_pod = self.client.get(read_path, headers=self.pod_lead_headers)
            self.assertEqual(res_pod.status_code, 403, f"Legacy POD_LEAD should be rejected on {read_path}")

            res_ops = self.client.get(read_path, headers=self.ops_headers)
            self.assertEqual(res_ops.status_code, 200, f"OPERATIONS_MANAGER failed to read {read_path}")

            res_admin = self.client.get(read_path, headers=self.admin_headers)
            self.assertEqual(res_admin.status_code, 200, f"ADMIN failed to read {read_path}")

    def test_operations_manager_and_admin_login_succeeds(self):
        """Verify OPERATIONS_MANAGER and ADMIN authentication and /auth/me work cleanly."""
        res_ops_login = self.client.post(
            "/api/v1/auth/login",
            json={"username": "test_ops_manager", "password": "OpsManager@123"},
        )
        self.assertEqual(res_ops_login.status_code, 200, res_ops_login.text)
        ops_token = res_ops_login.json()["access_token"]
        res_ops_me = self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {ops_token}"})
        self.assertEqual(res_ops_me.status_code, 200)
        self.assertEqual(res_ops_me.json()["role"], "OPERATIONS_MANAGER")

        res_admin_me = self.client.get("/api/v1/auth/me", headers=self.admin_headers)
        self.assertEqual(res_admin_me.status_code, 200)
        self.assertEqual(res_admin_me.json()["role"], "ADMIN")

    # =========================================================================
    # 3. OPERATIONS_MANAGER PERMISSIONS
    # =========================================================================

    def test_operations_manager_crud_and_forbidden_iam(self):
        """
        Verify that OPERATIONS_MANAGER can create and edit master data,
        but receives HTTP 403 on all User Management / IAM endpoints.
        """
        # Master Data Write: Create temporary employee
        emp_payload = {
            "employee_code": "OPS-SEC-01",
            "first_name": "OpsManager",
            "last_name": "Created",
            "email": "ops.sec.emp@datastraw.example.com",
            "employment_status": "ACTIVE",
            "employment_type": "FULL_TIME",
            "daily_capacity_hours": 8.0,
            "weekly_capacity_hours": 48.0,
        }
        res_create = self.client.post("/api/v1/employees", json=emp_payload, headers=self.ops_headers)
        self.assertEqual(res_create.status_code, 201, "OPERATIONS_MANAGER should be able to create employee")
        created_id = res_create.json()["employee_id"]

        # Clean up immediately
        self.client.delete(f"/api/v1/employees/{created_id}?force=true", headers=self.ops_headers)

        # IAM Restrictions: OPERATIONS_MANAGER must receive 403 on all /users endpoints
        iam_endpoints = [
            ("GET", "/api/v1/users", None),
            ("POST", "/api/v1/users", {"username": "hack_user", "email": "hack@test.com", "role": "ADMIN", "password": "Password123"}),
            ("PATCH", f"/api/v1/users/{self.admin_user.user_id}/role", {"role": "OPERATIONS_MANAGER"}),
            ("PATCH", f"/api/v1/users/{self.admin_user.user_id}/status", {"is_active": False}),
            ("DELETE", f"/api/v1/users/{self.admin_user.user_id}", None),
        ]
        for method, path, payload in iam_endpoints:
            with self.subTest(iam_endpoint=f"{method} {path}"):
                if method == "GET":
                    res = self.client.get(path, headers=self.ops_headers)
                elif method == "POST":
                    res = self.client.post(path, json=payload, headers=self.ops_headers)
                elif method == "PATCH":
                    res = self.client.patch(path, json=payload, headers=self.ops_headers)
                elif method == "DELETE":
                    res = self.client.delete(path, headers=self.ops_headers)
                self.assertEqual(res.status_code, 403, f"OPERATIONS_MANAGER accessed IAM {method} {path}!")

    # =========================================================================
    # 4. ADMIN USER MANAGEMENT & SAFETY CONTROLS
    # =========================================================================

    def test_admin_user_lifecycle_and_safety_checks(self):
        """
        Verify ADMIN can manage users, but cannot self-deactivate or self-delete.
        """
        # 1. Admin lists users -> 200
        res_list = self.client.get("/api/v1/users", headers=self.admin_headers)
        self.assertEqual(res_list.status_code, 200)

        # 1b. Reject creating POD_LEAD account or updating role to POD_LEAD
        from app.api.routes.users import ALLOWED_ROLES
        self.assertEqual(ALLOWED_ROLES, ["ADMIN", "OPERATIONS_MANAGER"])
        res_pod_create = self.client.post(
            "/api/v1/users",
            json={
                "username": "rejected_pod_lead",
                "email": "rejected_pod_lead@datastraw.in",
                "role": "POD_LEAD",
                "password": "TempSecure@123",
            },
            headers=self.admin_headers,
        )
        self.assertEqual(res_pod_create.status_code, 400)
        self.assertIn("ADMIN, OPERATIONS_MANAGER", res_pod_create.json()["detail"])

        # 2. Admin creates temporary ADMIN & OPERATIONS_MANAGER users -> 201 and login succeeds
        new_user_payload = {
            "username": "test_temp_user",
            "email": "test_temp_user@datastraw.in",
            "role": "OPERATIONS_MANAGER",
            "password": "TempSecure@123"
        }
        res_create = self.client.post("/api/v1/users", json=new_user_payload, headers=self.admin_headers)
        self.assertEqual(res_create.status_code, 201)
        temp_user_id = res_create.json()["user_id"]

        # Reject updating role to POD_LEAD -> 400
        res_bad_role = self.client.patch(
            f"/api/v1/users/{temp_user_id}/role",
            json={"role": "POD_LEAD"},
            headers=self.admin_headers,
        )
        self.assertEqual(res_bad_role.status_code, 400)

        # 3. Admin updates role of user to ADMIN -> 200 and login works
        res_role = self.client.patch(
            f"/api/v1/users/{temp_user_id}/role",
            json={"role": "ADMIN"},
            headers=self.admin_headers
        )
        self.assertEqual(res_role.status_code, 200)
        self.assertEqual(res_role.json()["role"], "ADMIN")

        res_temp_admin_login = self.client.post(
            "/api/v1/auth/login",
            json={"username": "test_temp_user", "password": "TempSecure@123"},
        )
        self.assertEqual(res_temp_admin_login.status_code, 200)
        self.assertEqual(res_temp_admin_login.json()["user"]["role"], "ADMIN")

        # 4. Admin deactivates user -> 200
        res_status = self.client.patch(
            f"/api/v1/users/{temp_user_id}/status",
            json={"is_active": False},
            headers=self.admin_headers
        )
        self.assertEqual(res_status.status_code, 200)
        self.assertFalse(res_status.json()["is_active"])

        # 5. Admin deletes temporary user -> 200
        res_del = self.client.delete(f"/api/v1/users/{temp_user_id}", headers=self.admin_headers)
        self.assertEqual(res_del.status_code, 200)

        # 6. Safety check: Admin cannot deactivate self -> 400
        res_self_deact = self.client.patch(
            f"/api/v1/users/{self.admin_user.user_id}/status",
            json={"is_active": False},
            headers=self.admin_headers
        )
        self.assertEqual(res_self_deact.status_code, 400)

        # 7. Safety check: Admin cannot delete self -> 400
        res_self_del = self.client.delete(
            f"/api/v1/users/{self.admin_user.user_id}",
            headers=self.admin_headers
        )
        self.assertEqual(res_self_del.status_code, 400)

    # =========================================================================
    # 5. INACTIVE USERS & INVALID/EXPIRED JWT TOKENS
    # =========================================================================

    def test_inactive_user_cannot_authenticate(self):
        """
        Verify that inactive users receive HTTP 403 Forbidden.
        """
        # Login attempt
        res_login = self.client.post(
            "/api/v1/auth/login",
            json={"username": "test_inactive_user", "password": "Inactive@123"}
        )
        self.assertEqual(res_login.status_code, 403)
        self.assertIn("inactive", res_login.json()["detail"].lower())

        # Direct token use
        res_get = self.client.get("/api/v1/auth/me", headers=self.inactive_headers)
        self.assertEqual(res_get.status_code, 403)

    def test_invalid_and_expired_jwt_tokens(self):
        """
        Verify that tampered and expired tokens are rejected with HTTP 401.
        """
        # Tampered token
        bad_headers = {"Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.badpayload.signature"}
        res_tampered = self.client.get("/api/v1/auth/me", headers=bad_headers)
        self.assertEqual(res_tampered.status_code, 401)

        # Expired token
        expired_token = create_access_token(
            subject=self.admin_user.username,
            role="ADMIN",
            expires_delta=timedelta(seconds=-60)
        )
        expired_headers = {"Authorization": f"Bearer {expired_token}"}
        res_expired = self.client.get("/api/v1/auth/me", headers=expired_headers)
        self.assertEqual(res_expired.status_code, 401)

    # =========================================================================
    # 6. READ API SECURITY & HTTP BOOTSTRAP REMOVAL VERIFICATION
    # =========================================================================

    def test_unauthenticated_read_requests_return_401(self):
        """
        Verify that all master data GET endpoints reject unauthenticated requests with HTTP 401.
        """
        read_endpoints = [
            "/api/v1/employees",
            "/api/v1/employees/E001",
            "/api/v1/pods",
            "/api/v1/pods/POD01",
            "/api/v1/brands",
            "/api/v1/brands/B001",
            "/api/v1/processes",
            "/api/v1/processes/P001",
            "/api/v1/assignments",
            "/api/v1/qualifications",
            "/api/v1/users",
        ]
        for path in read_endpoints:
            with self.subTest(endpoint=f"GET {path}"):
                res = self.client.get(path)
                self.assertEqual(res.status_code, 401, f"Expected 401 for unauthenticated GET {path}, got {res.status_code}")

    def test_http_bootstrap_endpoints_removed(self):
        """
        Verify that public HTTP admin initialization endpoints are permanently removed (404/405).
        Administrator creation is restricted exclusively to CLI.
        """
        res_init = self.client.post("/api/v1/auth/init-admin")
        self.assertIn(res_init.status_code, [404, 405])

        res_bootstrap = self.client.post("/api/v1/auth/bootstrap-admin", json={})
        self.assertIn(res_bootstrap.status_code, [404, 405])


if __name__ == "__main__":
    unittest.main()

