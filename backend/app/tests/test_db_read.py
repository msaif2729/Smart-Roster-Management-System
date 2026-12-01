import unittest
from fastapi.testclient import TestClient
from app.main import app
from app.core.security import create_access_token


class TestDatabaseConnectionAndMasterRead(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        token = create_access_token(subject="admin", role="ADMIN")
        self.auth_headers = {"Authorization": f"Bearer {token}"}

    def test_root_endpoint(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "online")
        self.assertIn("health_endpoint", data)

    def test_database_health_check(self):
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "healthy")
        self.assertEqual(data["database"], "connected")
        self.assertGreaterEqual(data["table_counts"]["employees"], 30)
        self.assertEqual(data["table_counts"]["pods"], 4)
        self.assertEqual(data["table_counts"]["brands"], 20)
        self.assertEqual(data["table_counts"]["processes"], 4)
        self.assertEqual(data["table_counts"]["employee_assignments"], 368)
        self.assertEqual(data["table_counts"]["employee_qualifications"], 120)

    def test_all_22_tables_summary(self):
        response = self.client.get("/api/v1/test/summary")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["total_tables"], 22)
        counts = data["counts"]
        self.assertGreaterEqual(counts["employees"], 30)
        self.assertEqual(counts["pods"], 4)
        self.assertEqual(counts["brands"], 20)
        self.assertEqual(counts["processes"], 4)
        self.assertEqual(counts["coverage_requirements"], 80)
        self.assertEqual(counts["process_working_rules"], 80)
        self.assertEqual(counts["weekly_off_policies"], 30)
        self.assertEqual(counts["shifts"], 3)

    def test_read_employees_live_data(self):
        response = self.client.get("/api/v1/test/employees?limit=5", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        employees = response.json()
        self.assertEqual(len(employees), 5)
        self.assertTrue(all("employee_id" in e and "email" in e for e in employees))

    def test_read_pods_live_data(self):
        response = self.client.get("/api/v1/test/pods", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        pods = response.json()
        self.assertEqual(len(pods), 4)
        total_members = sum(p["member_count"] for p in pods)
        self.assertGreaterEqual(total_members, 30)

    def test_read_brands_live_data(self):
        response = self.client.get("/api/v1/test/brands?limit=25", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        brands = response.json()
        self.assertEqual(len(brands), 20)
        single_primary = sum(1 for b in brands if b["staffing_type"] == "SINGLE_PRIMARY")
        multi_primary = sum(1 for b in brands if b["staffing_type"] == "MULTI_PRIMARY")
        self.assertEqual(single_primary, 16)
        self.assertEqual(multi_primary, 4)

    def test_read_processes_live_data(self):
        response = self.client.get("/api/v1/test/processes", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        processes = response.json()
        self.assertEqual(len(processes), 4)
        codes = [p["process_code"] for p in processes]
        self.assertCountEqual(codes, ["CS", "ACC", "NDR", "RET"])

    def test_unauthenticated_read_returns_401(self):
        """
        Verify that unauthenticated read requests to test master data return HTTP 401.
        """
        for path in ["/api/v1/test/employees", "/api/v1/test/pods", "/api/v1/test/brands", "/api/v1/test/processes"]:
            res = self.client.get(path)
            self.assertEqual(res.status_code, 401, f"Expected 401 for unauthenticated {path}")


if __name__ == "__main__":
    unittest.main()
