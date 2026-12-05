import unittest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import SessionLocal
from app.models.auth import AppUser
from app.core.security import create_access_token, hash_password


class TestSchedulingRBAC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()

        # Ensure demo users exist
        for u_name, u_email, u_role in [
            ("admin", "admin@datastraw.in", "ADMIN"),
            ("ops_manager", "ops@datastraw.in", "OPERATIONS_MANAGER"),
            ("pod_lead", "podlead@datastraw.in", "POD_LEAD")
        ]:
            u = cls.db.query(AppUser).filter(AppUser.username == u_name).first()
            if not u:
                u = AppUser(
                    username=u_name,
                    email=u_email,
                    hashed_password=hash_password("DataStraw@2026"),
                    role=u_role,
                    is_active=True
                )
                cls.db.add(u)
                cls.db.commit()

        cls.admin_token = create_access_token(subject="admin", role="ADMIN")
        cls.admin_headers = {"Authorization": f"Bearer {cls.admin_token}"}

        cls.ops_token = create_access_token(subject="ops_manager", role="OPERATIONS_MANAGER")
        cls.ops_headers = {"Authorization": f"Bearer {cls.ops_token}"}

        cls.pod_lead_token = create_access_token(subject="pod_lead", role="POD_LEAD")
        cls.pod_lead_headers = {"Authorization": f"Bearer {cls.pod_lead_token}"}

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_01_unauthenticated_read_returns_401(self):
        endpoints = [
            "/api/v1/working-rules",
            "/api/v1/coverage-requirements",
            "/api/v1/holidays",
            "/api/v1/weekly-off-policies",
            "/api/v1/employee-preferences",
            "/api/v1/leave-requests",
            "/api/v1/availability",
            "/api/v1/comp-offs",
            "/api/v1/shifts",
            "/api/v1/employee-capacity"
        ]
        for ep in endpoints:
            res = self.client.get(ep)
            self.assertEqual(res.status_code, 401, f"Endpoint {ep} should reject unauthenticated read with 401")

    def test_02_unauthenticated_write_returns_401(self):
        endpoints = [
            ("/api/v1/working-rules", {}),
            ("/api/v1/coverage-requirements", {}),
            ("/api/v1/holidays", {}),
            ("/api/v1/weekly-off-policies", {}),
            ("/api/v1/employee-preferences", {}),
            ("/api/v1/leave-requests", {}),
            ("/api/v1/availability", {}),
            ("/api/v1/comp-offs", {}),
            ("/api/v1/shifts", {}),
            ("/api/v1/employee-capacity", {})
        ]
        for ep, body in endpoints:
            res = self.client.post(ep, json=body)
            self.assertEqual(res.status_code, 401, f"Endpoint {ep} should reject unauthenticated write with 401")

    def test_03_pod_lead_rejected_and_supported_roles_can_read_scheduling_endpoints(self):
        endpoints = [
            "/api/v1/working-rules",
            "/api/v1/coverage-requirements",
            "/api/v1/holidays",
            "/api/v1/weekly-off-policies",
            "/api/v1/employee-preferences",
            "/api/v1/leave-requests",
            "/api/v1/availability",
            "/api/v1/comp-offs",
            "/api/v1/shifts",
            "/api/v1/employee-capacity"
        ]
        for ep in endpoints:
            res_pod = self.client.get(ep, headers=self.pod_lead_headers)
            self.assertEqual(res_pod.status_code, 403, f"Endpoint {ep} must reject legacy POD_LEAD with 403")
            res_ops = self.client.get(ep, headers=self.ops_headers)
            self.assertEqual(res_ops.status_code, 200, f"Endpoint {ep} should allow OPERATIONS_MANAGER read with 200")
            res_admin = self.client.get(ep, headers=self.admin_headers)
            self.assertEqual(res_admin.status_code, 200, f"Endpoint {ep} should allow ADMIN read with 200")

    def test_04_pod_lead_write_requests_return_403(self):
        post_endpoints = [
            "/api/v1/working-rules",
            "/api/v1/coverage-requirements",
            "/api/v1/holidays",
            "/api/v1/weekly-off-policies",
            "/api/v1/employee-preferences",
            "/api/v1/leave-requests",
            "/api/v1/availability",
            "/api/v1/comp-offs",
            "/api/v1/shifts",
            "/api/v1/employee-capacity"
        ]
        for ep in post_endpoints:
            res = self.client.post(ep, json={}, headers=self.pod_lead_headers)
            self.assertEqual(res.status_code, 403, f"Endpoint {ep} should reject POD_LEAD write with 403")

        # Test approval action endpoints
        res_app_leave = self.client.post("/api/v1/leave-requests/LR001/approve", headers=self.pod_lead_headers)
        self.assertEqual(res_app_leave.status_code, 403)

        res_app_co = self.client.post("/api/v1/comp-offs/CO001/approve", headers=self.pod_lead_headers)
        self.assertEqual(res_app_co.status_code, 403)

    def test_05_operations_manager_can_access_scheduling(self):
        res_read = self.client.get("/api/v1/shifts", headers=self.ops_headers)
        self.assertEqual(res_read.status_code, 200)

        res_iam = self.client.get("/api/v1/users", headers=self.ops_headers)
        self.assertEqual(res_iam.status_code, 403)

    def test_06_approval_rbac_admin_and_ops_manager_permitted(self):
        """Verify that ADMIN and OPERATIONS_MANAGER can approve/reject, while POD_LEAD is forbidden."""
        # 1. Create a test leave request as ADMIN
        lr_payload = {
            "employee_id": "E002",
            "start_date": "2027-08-01",
            "end_date": "2027-08-03",
            "leave_type": "PLANNED",
            "reason": "RBAC verification leave"
        }
        res_create = self.client.post("/api/v1/leave-requests", json=lr_payload, headers=self.admin_headers)
        self.assertEqual(res_create.status_code, 201)
        lr_id = res_create.json()["leave_request_id"]

        try:
            # 2. POD_LEAD cannot approve or reject
            res_pod_app = self.client.post(f"/api/v1/leave-requests/{lr_id}/approve", headers=self.pod_lead_headers)
            self.assertEqual(res_pod_app.status_code, 403)
            res_pod_rej = self.client.post(f"/api/v1/leave-requests/{lr_id}/reject", json={"reason": "Denied"}, headers=self.pod_lead_headers)
            self.assertEqual(res_pod_rej.status_code, 403)

            # 3. OPERATIONS_MANAGER can approve
            res_ops_app = self.client.post(f"/api/v1/leave-requests/{lr_id}/approve", headers=self.ops_headers)
            self.assertEqual(res_ops_app.status_code, 200)
            self.assertEqual(res_ops_app.json()["status"], "APPROVED")
            self.assertEqual(res_ops_app.json()["approver_role"], "OPERATIONS_MANAGER")
            self.assertEqual(res_ops_app.json()["approver_username"], "ops_manager")
        finally:
            self.client.delete(f"/api/v1/leave-requests/{lr_id}", headers=self.admin_headers)

        # 4. Comp-off RBAC verification
        co_payload = {
            "employee_id": "E002",
            "comp_off_date": "2027-08-15",
            "earned_date": "2027-08-10",
            "reason": "RBAC verification comp-off"
        }
        res_co_create = self.client.post("/api/v1/comp-offs", json=co_payload, headers=self.admin_headers)
        self.assertEqual(res_co_create.status_code, 201)
        co_id = res_co_create.json()["comp_off_id"]

        try:
            # POD_LEAD cannot approve or reject
            res_pod_co_app = self.client.post(f"/api/v1/comp-offs/{co_id}/approve", headers=self.pod_lead_headers)
            self.assertEqual(res_pod_co_app.status_code, 403)
            res_pod_co_rej = self.client.post(f"/api/v1/comp-offs/{co_id}/reject", json={"reason": "Denied"}, headers=self.pod_lead_headers)
            self.assertEqual(res_pod_co_rej.status_code, 403)

            # OPERATIONS_MANAGER can reject
            res_ops_co_rej = self.client.post(f"/api/v1/comp-offs/{co_id}/reject", json={"reason": "Operational demand"}, headers=self.ops_headers)
            self.assertEqual(res_ops_co_rej.status_code, 200)
            self.assertEqual(res_ops_co_rej.json()["status"], "REJECTED")
            self.assertEqual(res_ops_co_rej.json()["approver_role"], "OPERATIONS_MANAGER")
            self.assertEqual(res_ops_co_rej.json()["approver_username"], "ops_manager")
        finally:
            self.client.delete(f"/api/v1/comp-offs/{co_id}", headers=self.admin_headers)


if __name__ == "__main__":
    unittest.main()
