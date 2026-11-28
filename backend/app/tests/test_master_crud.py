import unittest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import SessionLocal
from app.models.master import Employee, Pod, Brand, Process, EmployeeQualification, EmployeeAssignment
from app.core.security import create_access_token


class TestMasterDataCRUD(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.db = SessionLocal()
        token = create_access_token(subject="admin", role="ADMIN")
        self.auth_headers = {"Authorization": f"Bearer {token}"}

    def tearDown(self):
        self.db.close()

    def test_employees_list_and_search(self):
        # 1. Total employees should be at least 30 baseline
        res = self.client.get("/api/v1/employees", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertGreaterEqual(data["total"], 30)

        # 2. Search by name 'Rahul'
        res_search = self.client.get("/api/v1/employees?search=Rahul", headers=self.auth_headers)
        self.assertEqual(res_search.status_code, 200)
        search_data = res_search.json()
        self.assertGreaterEqual(search_data["total"], 1)
        self.assertEqual(search_data["items"][0]["first_name"], "Rahul")

        # 3. Filter by Pod POD01
        res_pod = self.client.get("/api/v1/employees?pod_id=POD01", headers=self.auth_headers)
        self.assertEqual(res_pod.status_code, 200)
        self.assertTrue(all(e["pod_id"] == "POD01" for e in res_pod.json()["items"]))

    def test_employee_detail(self):
        res = self.client.get("/api/v1/employees/E001", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        emp = res.json()
        self.assertEqual(emp["employee_id"], "E001")
        self.assertIn("qualifications", emp)
        self.assertIn("assignments", emp)
        self.assertGreater(len(emp["qualifications"]), 0)
        self.assertGreater(len(emp["assignments"]), 0)

    def test_employee_create_update_and_cleanup(self):
        # Create
        new_payload = {
            "employee_code": "TEST-EMP-999",
            "first_name": "TestUnit",
            "last_name": "Developer",
            "email": "test.unit.dev@datastraw.example.com",
            "pod_id": "POD01",
            "employment_status": "ACTIVE",
            "employment_type": "FULL_TIME",
            "daily_capacity_hours": 8.0,
            "weekly_capacity_hours": 48.0,
            "hire_date": "2026-01-01",
            "notes": "Temporary test unit employee"
        }
        res_create = self.client.post("/api/v1/employees", json=new_payload, headers=self.auth_headers)
        self.assertEqual(res_create.status_code, 201)
        created_emp = res_create.json()
        emp_id = created_emp["employee_id"]
        self.assertEqual(created_emp["first_name"], "TestUnit")

        try:
            # Update
            res_update = self.client.put(f"/api/v1/employees/{emp_id}", json={"first_name": "TestUnitUpdated"}, headers=self.auth_headers)
            self.assertEqual(res_update.status_code, 200)
            self.assertEqual(res_update.json()["first_name"], "TestUnitUpdated")

            # Patch status
            res_patch = self.client.patch(f"/api/v1/employees/{emp_id}/status?status_val=INACTIVE", headers=self.auth_headers)
            self.assertEqual(res_patch.status_code, 200)
            self.assertEqual(res_patch.json()["employment_status"], "INACTIVE")
        finally:
            # Clean up test employee to keep original 30 employees
            self.db.query(Employee).filter(Employee.employee_id == emp_id).delete()
            self.db.commit()

    def test_pods_list_and_detail(self):
        res = self.client.get("/api/v1/pods", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        pods = res.json()
        self.assertEqual(len(pods), 4)

        res_detail = self.client.get("/api/v1/pods/POD01", headers=self.auth_headers)
        self.assertEqual(res_detail.status_code, 200)
        pod1 = res_detail.json()
        self.assertEqual(pod1["pod_id"], "POD01")
        self.assertGreater(len(pod1["members"]), 0)

    def test_brands_list_and_filters(self):
        res = self.client.get("/api/v1/brands", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        brands = res.json()
        self.assertEqual(brands["total"], 20)

        res_single = self.client.get("/api/v1/brands?staffing_type=SINGLE_PRIMARY", headers=self.auth_headers)
        self.assertEqual(res_single.status_code, 200)
        self.assertEqual(res_single.json()["total"], 16)

        res_multi = self.client.get("/api/v1/brands?staffing_type=MULTI_PRIMARY", headers=self.auth_headers)
        self.assertEqual(res_multi.status_code, 200)
        self.assertEqual(res_multi.json()["total"], 4)

    def test_processes_list(self):
        res = self.client.get("/api/v1/processes", headers=self.auth_headers)
        self.assertEqual(res.status_code, 200)
        processes = res.json()
        self.assertEqual(len(processes), 4)
        codes = [p["process_code"] for p in processes]
        self.assertCountEqual(codes, ["CS", "ACC", "NDR", "RET"])

    def test_assignments_and_qualifications(self):
        # Assignments for employee E001
        res_asg = self.client.get("/api/v1/assignments?employee_id=E001", headers=self.auth_headers)
        self.assertEqual(res_asg.status_code, 200)
        self.assertGreater(res_asg.json()["total"], 0)

        # Qualifications for employee E001
        res_qual = self.client.get("/api/v1/qualifications?employee_id=E001", headers=self.auth_headers)
        self.assertEqual(res_qual.status_code, 200)
        self.assertGreater(len(res_qual.json()), 0)


if __name__ == "__main__":
    unittest.main()

