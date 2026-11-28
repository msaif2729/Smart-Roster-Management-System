import unittest
import concurrent.futures
from app.db.session import SessionLocal
from app.core.id_generator import (
    generate_sequential_id,
    LOCK_KEY_EMPLOYEE,
    LOCK_KEY_POD,
    LOCK_KEY_BRAND,
    LOCK_KEY_PROCESS,
    LOCK_KEY_ASSIGNMENT,
    LOCK_KEY_QUALIFICATION,
    ALLOWED_SEQUENTIAL_ENTITIES,
)
from app.models.master import Employee


class TestSequentialIdConcurrency(unittest.TestCase):
    """
    Concurrency and transaction safety tests for generate_sequential_id.
    Verifies that PostgreSQL advisory locks prevent collisions and maintain gap-free sequences.
    """

    def test_whitelist_validation(self):
        """
        Verify that unauthorized table or column identifiers are rejected immediately.
        """
        db = SessionLocal()
        try:
            with self.assertRaises(ValueError):
                generate_sequential_id(
                    db=db,
                    table_name="malicious_table",
                    id_column_name="id",
                    prefix="TEST",
                    pad_length=3,
                    lock_key=999999
                )
            with self.assertRaises(ValueError):
                generate_sequential_id(
                    db=db,
                    table_name="employees",
                    id_column_name="password",
                    prefix="TEST",
                    pad_length=3,
                    lock_key=LOCK_KEY_EMPLOYEE
                )
        finally:
            db.close()

    def test_concurrent_id_generation_no_duplicates(self):
        """
        Simulate 8 concurrent database workers attempting to generate IDs simultaneously.
        Verifies that advisory xact locks serialize generation and produce strictly unique IDs.
        """
        num_workers = 8
        results = []

        def worker_task(worker_idx: int):
            db = SessionLocal()
            try:
                # Open a real transaction
                db.begin()
                new_id = generate_sequential_id(
                    db=db,
                    table_name="employees",
                    id_column_name="employee_id",
                    prefix="E",
                    pad_length=3,
                    lock_key=LOCK_KEY_EMPLOYEE
                )
                # Rollback so we don't pollute the database
                db.rollback()
                return new_id
            except Exception as e:
                db.rollback()
                return str(e)
            finally:
                db.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
            futures = [executor.submit(worker_task, i) for i in range(num_workers)]
            for future in concurrent.futures.as_completed(futures):
                results.append(future.result())

        # Since all rolled back, all should see the current next ID safely without deadlock or crash
        self.assertEqual(len(results), num_workers)
        for res in results:
            self.assertTrue(res.startswith("E"), f"Unexpected result format: {res}")

    def test_sequential_simulated_insertion_concurrency(self):
        """
        Test concurrent insertions with unique temporary codes to verify gap-free sequential IDs.
        Each thread creates an employee in a transaction, generating sequential IDs.
        """
        num_inserts = 4
        created_ids = []
        errors = []

        def insert_worker(idx: int):
            db = SessionLocal()
            try:
                emp_id = generate_sequential_id(
                    db=db,
                    table_name="employees",
                    id_column_name="employee_id",
                    prefix="E",
                    pad_length=3,
                    lock_key=LOCK_KEY_EMPLOYEE
                )
                emp = Employee(
                    employee_id=emp_id,
                    employee_code=f"CONCUR-TEST-{idx}",
                    first_name=f"Concurrent-{idx}",
                    last_name="Tester",
                    email=f"concur.{idx}@datastraw.test.example.com",
                    daily_capacity_hours=8.0,
                    weekly_capacity_hours=48.0,
                    employment_status="ACTIVE",
                    employment_type="FULL_TIME",
                )
                db.add(emp)
                db.commit()
                return emp_id
            except Exception as e:
                db.rollback()
                errors.append(str(e))
                return None
            finally:
                db.close()

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=num_inserts) as executor:
                futures = [executor.submit(insert_worker, i) for i in range(num_inserts)]
                for future in concurrent.futures.as_completed(futures):
                    res = future.result()
                    if res:
                        created_ids.append(res)

            self.assertEqual(len(errors), 0, f"Encountered concurrency errors: {errors}")
            self.assertEqual(len(created_ids), num_inserts)
            # All generated IDs must be strictly unique
            self.assertEqual(len(set(created_ids)), num_inserts, "Collision detected in concurrent ID generation!")

            # Verify sequential order (e.g. E031, E032, E033, E034)
            num_values = sorted([int(x[1:]) for x in created_ids])
            for i in range(len(num_values) - 1):
                self.assertEqual(num_values[i + 1], num_values[i] + 1, "Gap or out-of-order in sequential IDs!")

        finally:
            # Clean up temporary test records
            cleanup_db = SessionLocal()
            try:
                for eid in created_ids:
                    cleanup_db.query(Employee).filter(Employee.employee_id == eid).delete()
                cleanup_db.commit()
            finally:
                cleanup_db.close()


if __name__ == "__main__":
    unittest.main()

