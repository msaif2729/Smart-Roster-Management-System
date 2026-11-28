import unittest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import SessionLocal
from app.models.master import Employee, Pod, Brand, Process, EmployeeQualification, EmployeeAssignment
from app.models.auth import AppUser
from app.core.security import create_access_token


class TestEndToEndModule1Lifecycle(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.db = SessionLocal()
        self.created_emp_id = None
        self.created_qual_id = None
        self.created_asg_id = None
        token = create_access_token(subject="admin", role="ADMIN")
        self.auth_headers = {"Authorization": f"Bearer {token}"}

    def tearDown(self):
        # Clean up ONLY test records created during this test
        if self.created_asg_id:
            self.db.query(EmployeeAssignment).filter(EmployeeAssignment.assignment_id == self.created_asg_id).delete()
        if self.created_qual_id:
            self.db.query(EmployeeQualification).filter(EmployeeQualification.qualification_id == self.created_qual_id).delete()
        if self.created_emp_id:
            self.db.query(Employee).filter(Employee.employee_id == self.created_emp_id).delete()
        self.db.commit()
        self.db.close()

    def test_complete_employee_lifecycle(self):
        # Step 1: Create an employee
        emp_payload = {
            "employee_code": "E2E-TEST-001",
            "first_name": "Kavita",
            "last_name": "Sharma",
            "email": "kavita.sharma.test@datastraw.example.com",
            "pod_id": "POD01",
            "employment_status": "ACTIVE",
            "employment_type": "FULL_TIME",
            "daily_capacity_hours": 8.0,
            "weekly_capacity_hours": 48.0,
            "hire_date": "2026-11-01",
            "notes": "E2E Verification Employee"
        }
        res_create = self.client.post("/api/v1/employees", json=emp_payload, headers=self.auth_headers)
        self.assertEqual(res_create.status_code, 201)
        created_emp = res_create.json()
        self.created_emp_id = created_emp["employee_id"]
        self.assertTrue(self.created_emp_id.startswith("E"))
        self.assertEqual(created_emp["first_name"], "Kavita")
        print(f"Step 1: Created employee {self.created_emp_id} - SUCCESS")

        # Step 2: Assign employee to a pod (Update pod to POD02)
        res_pod_update = self.client.put(
            f"/api/v1/employees/{self.created_emp_id}",
            json={"pod_id": "POD02"},
            headers=self.auth_headers
        )
        self.assertEqual(res_pod_update.status_code, 200)
        self.assertEqual(res_pod_update.json()["pod_id"], "POD02")
        print(f"Step 2: Reassigned employee to POD02 - SUCCESS")

        # Step 3: Add a process qualification (e.g. P001 - CS)
        qual_payload = {
            "employee_id": self.created_emp_id,
            "process_id": "P001",
            "proficiency_level": "ADVANCED",
            "is_active": True,
            "certified_on": "2026-11-15"
        }
        res_qual = self.client.post("/api/v1/qualifications", json=qual_payload, headers=self.auth_headers)
        self.assertEqual(res_qual.status_code, 201)
        created_qual = res_qual.json()
        self.created_qual_id = created_qual["qualification_id"]
        self.assertTrue(self.created_qual_id.startswith("Q"))
        self.assertEqual(created_qual["proficiency_level"], "ADVANCED")
        print(f"Step 3: Added qualification {self.created_qual_id} - SUCCESS")

        # Step 4: Assign employee to brand B001 and process P001
        asg_payload = {
            "employee_id": self.created_emp_id,
            "brand_id": "B001",
            "process_id": "P001",
            "assignment_type": "PRIMARY",
            "priority": 1,
            "valid_from": "2026-12-01",
            "valid_to": "2026-12-31",
            "is_active": True,
            "notes": "E2E primary assignment"
        }
        res_asg = self.client.post("/api/v1/assignments", json=asg_payload, headers=self.auth_headers)
        self.assertEqual(res_asg.status_code, 201)
        created_asg = res_asg.json()
        self.created_asg_id = created_asg["assignment_id"]
        self.assertTrue(self.created_asg_id.startswith("ASG"))
        self.assertEqual(created_asg["assignment_type"], "PRIMARY")
        print(f"Step 4: Assigned employee to B001 (ASG: {self.created_asg_id}) - SUCCESS")

        # Step 5: Edit the employee (change notes & capacity)
        res_edit_emp = self.client.put(
            f"/api/v1/employees/{self.created_emp_id}",
            json={"first_name": "Kavita-Updated", "daily_capacity_hours": 7.5},
            headers=self.auth_headers
        )
        self.assertEqual(res_edit_emp.status_code, 200)
        self.assertEqual(res_edit_emp.json()["first_name"], "Kavita-Updated")
        self.assertEqual(float(res_edit_emp.json()["daily_capacity_hours"]), 7.5)
        print("Step 5: Edited employee details & capacity - SUCCESS")

        # Step 6: Update the assignment (change assignment_type to BACKUP)
        res_edit_asg = self.client.put(
            f"/api/v1/assignments/{self.created_asg_id}",
            json={"assignment_type": "BACKUP", "priority": 2},
            headers=self.auth_headers
        )
        self.assertEqual(res_edit_asg.status_code, 200)
        self.assertEqual(res_edit_asg.json()["assignment_type"], "BACKUP")
        self.assertEqual(res_edit_asg.json()["priority"], 2)
        print("Step 6: Updated assignment to BACKUP - SUCCESS")

        # Step 7: Deactivate the employee
        res_deact = self.client.patch(
            f"/api/v1/employees/{self.created_emp_id}/status?status_val=INACTIVE",
            headers=self.auth_headers
        )
        self.assertEqual(res_deact.status_code, 200)
        self.assertEqual(res_deact.json()["employment_status"], "INACTIVE")
        print("Step 7: Deactivated employee - SUCCESS")

        # Step 8: Verify in PostgreSQL directly and via API detail endpoint
        res_verify_api = self.client.get(f"/api/v1/employees/{self.created_emp_id}", headers=self.auth_headers)
        self.assertEqual(res_verify_api.status_code, 200)
        detail = res_verify_api.json()
        self.assertEqual(detail["employment_status"], "INACTIVE")
        self.assertEqual(len(detail["qualifications"]), 1)
        self.assertEqual(len(detail["assignments"]), 1)
        self.assertEqual(detail["assignments"][0]["assignment_type"], "BACKUP")

        # Direct DB verification
        pg_emp = self.db.query(Employee).filter(Employee.employee_id == self.created_emp_id).first()
        self.assertIsNotNone(pg_emp)
        self.assertEqual(pg_emp.employment_status, "INACTIVE")
        self.assertEqual(pg_emp.pod_id, "POD02")
        print("Step 8: Verified in PostgreSQL and API - SUCCESS")


if __name__ == "__main__":
    unittest.main()

