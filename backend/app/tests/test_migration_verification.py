import unittest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from app.db.session import engine


class TestAppUsersMigrationAndDatabaseIntegrity(unittest.TestCase):
    def test_01_all_22_tables_row_counts_intact(self):
        """Verify that all 22 original tables exist and reflect expected synthetic baseline counts."""
        expected_counts = {
            "employees": 30,
            "pods": 4,
            "brands": 20,
            "processes": 4,
            "employee_assignments": 368,
            "employee_qualifications": 120,
            "process_working_rules": 80,
            "coverage_requirements": 80,
            "weekly_off_policies": 30,
            "weekly_off_policy_days": 0,
            "employee_preferences": 30,
            "public_holidays": 24,
            "employee_availability": 2,
            "comp_offs": 1,
            "shifts": 3,
            "employee_capacity": 30,
        }
        min_counts = {
            "leave_requests": 2,
            "roster_runs": 0,
            "roster_assignments": 0,
            "roster_conflicts": 0,
            "roster_approvals": 0,
            "roster_change_logs": 0,
        }
        with engine.connect() as conn:
            for table_name, expected_count in expected_counts.items():
                actual_count = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar()
                self.assertEqual(
                    actual_count,
                    expected_count,
                    f"Row count mismatch for table '{table_name}': expected {expected_count}, got {actual_count}"
                )
            for table_name, min_count in min_counts.items():
                actual_count = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar()
                self.assertGreaterEqual(
                    actual_count,
                    min_count,
                    f"Row count too low for table '{table_name}': expected >= {min_count}, got {actual_count}"
                )

    def test_02_app_users_valid_insert(self):
        """Verify that a valid user can be inserted."""
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(
                    text("""
                        INSERT INTO app_users (username, email, hashed_password, role, employee_id)
                        VALUES (:u, :e, :h, :r, :emp)
                    """),
                    {"u": "TestUnitAdmin", "e": "test.unit.admin@datastraw.in", "h": "hash123", "r": "ADMIN", "emp": "E001"}
                )
                cnt = conn.execute(text("SELECT COUNT(*) FROM app_users WHERE username = 'TestUnitAdmin'")).scalar()
                self.assertEqual(cnt, 1)
            finally:
                trans.rollback()

    def test_03_role_check_constraint_rejects_invalid_role(self):
        """Verify that chk_app_users_role rejects roles outside ADMIN, OPERATIONS_MANAGER, POD_LEAD."""
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                with self.assertRaises(IntegrityError):
                    conn.execute(
                        text("""
                            INSERT INTO app_users (username, email, hashed_password, role)
                            VALUES (:u, :e, :h, :r)
                        """),
                        {"u": "BadUser", "e": "bad@datastraw.in", "h": "hash123", "r": "SUPER_ADMIN"}
                    )
            finally:
                trans.rollback()

    def test_04_case_insensitive_username_uniqueness(self):
        """Verify that ix_app_users_username_lower rejects case-variant duplicates."""
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(
                    text("""
                        INSERT INTO app_users (username, email, hashed_password, role)
                        VALUES (:u, :e, :h, :r)
                    """),
                    {"u": "JohnDoe", "e": "john1@datastraw.in", "h": "hash123", "r": "OPERATIONS_MANAGER"}
                )
                with self.assertRaises(IntegrityError):
                    conn.execute(
                        text("""
                            INSERT INTO app_users (username, email, hashed_password, role)
                            VALUES (:u, :e, :h, :r)
                        """),
                        {"u": "johndoe", "e": "john2@datastraw.in", "h": "hash123", "r": "OPERATIONS_MANAGER"}
                    )
            finally:
                trans.rollback()

    def test_05_case_insensitive_email_uniqueness(self):
        """Verify that ix_app_users_email_lower rejects case-variant email duplicates."""
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(
                    text("""
                        INSERT INTO app_users (username, email, hashed_password, role)
                        VALUES (:u, :e, :h, :r)
                    """),
                    {"u": "UserOne", "e": "Support@DataStraw.in", "h": "hash123", "r": "OPERATIONS_MANAGER"}
                )
                with self.assertRaises(IntegrityError):
                    conn.execute(
                        text("""
                            INSERT INTO app_users (username, email, hashed_password, role)
                            VALUES (:u, :e, :h, :r)
                        """),
                        {"u": "UserTwo", "e": "support@datastraw.in", "h": "hash123", "r": "OPERATIONS_MANAGER"}
                    )
            finally:
                trans.rollback()

    def test_06_unique_employee_id_constraint(self):
        """Verify that uq_app_users_employee_id prevents multiple accounts for the same employee."""
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(
                    text("""
                        INSERT INTO app_users (username, email, hashed_password, role, employee_id)
                        VALUES (:u, :e, :h, :r, :emp)
                    """),
                    {"u": "EmpUser1", "e": "emp1@datastraw.in", "h": "hash123", "r": "POD_LEAD", "emp": "E002"}
                )
                with self.assertRaises(IntegrityError):
                    conn.execute(
                        text("""
                            INSERT INTO app_users (username, email, hashed_password, role, employee_id)
                            VALUES (:u, :e, :h, :r, :emp)
                        """),
                        {"u": "EmpUser2", "e": "emp2@datastraw.in", "h": "hash123", "r": "POD_LEAD", "emp": "E002"}
                    )
            finally:
                trans.rollback()

    def test_07_nullable_employee_id_allows_multiple_admins(self):
        """Verify that NULL employee_id is permitted for multiple non-employee administrators."""
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                initial_nulls = conn.execute(text("SELECT COUNT(*) FROM app_users WHERE employee_id IS NULL")).scalar()
                conn.execute(
                    text("""
                        INSERT INTO app_users (username, email, hashed_password, role, employee_id)
                        VALUES (:u, :e, :h, :r, NULL)
                    """),
                    {"u": "AdminNull1", "e": "admin.null.1@datastraw.in", "h": "hash123", "r": "ADMIN"}
                )
                conn.execute(
                    text("""
                        INSERT INTO app_users (username, email, hashed_password, role, employee_id)
                        VALUES (:u, :e, :h, :r, NULL)
                    """),
                    {"u": "AdminNull2", "e": "admin.null.2@datastraw.in", "h": "hash123", "r": "ADMIN"}
                )
                cnt = conn.execute(text("SELECT COUNT(*) FROM app_users WHERE employee_id IS NULL")).scalar()
                self.assertEqual(cnt, initial_nulls + 2)
            finally:
                trans.rollback()

    def test_08_migration_0002_columns_and_foreign_keys(self):
        """Verify Migration 0002 added all 6 columns and ON DELETE RESTRICT FK constraints."""
        with engine.connect() as conn:
            # 1. Verify all 6 columns exist in information_schema
            cols = conn.execute(text("""
                SELECT table_name, column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_name IN ('leave_requests', 'comp_offs')
                  AND column_name IN ('approved_by_user_id', 'decided_at', 'approver_snapshot', 'approved_by')
                ORDER BY table_name, column_name
            """)).fetchall()
            col_map = {(row[0], row[1]): (row[2], row[3]) for row in cols}

            # Check leave_requests columns
            self.assertIn(('leave_requests', 'approved_by'), col_map)
            self.assertIn(('leave_requests', 'approved_by_user_id'), col_map)
            self.assertIn(('leave_requests', 'decided_at'), col_map)
            self.assertIn(('leave_requests', 'approver_snapshot'), col_map)

            # Check comp_offs columns
            self.assertIn(('comp_offs', 'approved_by'), col_map)
            self.assertIn(('comp_offs', 'approved_by_user_id'), col_map)
            self.assertIn(('comp_offs', 'decided_at'), col_map)
            self.assertIn(('comp_offs', 'approver_snapshot'), col_map)

            # 2. Verify foreign key delete rule is 'r' (RESTRICT) for both
            fk_rules = conn.execute(text("""
                SELECT c.conname, c.confdeltype, t.relname AS table_name
                FROM pg_constraint c
                JOIN pg_class t ON c.conrelid = t.oid
                WHERE c.contype = 'f'
                  AND c.conname IN ('fk_leave_requests_approved_by_user_id', 'fk_comp_offs_approved_by_user_id')
            """)).fetchall()
            self.assertEqual(len(fk_rules), 2)
            for row in fk_rules:
                self.assertEqual(row[1], 'r', f"FK {row[0]} on {row[2]} must have confdeltype='r' (RESTRICT)")

    def test_09_historical_approvals_and_foreign_key_protection(self):
        """Verify historical seed rows remain unchanged and ON DELETE RESTRICT blocks deletion of approvers."""
        # 1. Historical baseline rows check
        with engine.connect() as conn:
            lr_rows = conn.execute(text("SELECT leave_request_id, status, approved_by, approved_by_user_id FROM leave_requests ORDER BY leave_request_id")).fetchall()
            self.assertGreaterEqual(len(lr_rows), 2)
            self.assertEqual(lr_rows[0][0], 'LR001')
            self.assertEqual(lr_rows[0][1], 'APPROVED')
            self.assertEqual(lr_rows[0][2], 'E001')
            self.assertIsNone(lr_rows[0][3])

            co_rows = conn.execute(text("SELECT comp_off_id, status, approved_by, approved_by_user_id FROM comp_offs ORDER BY comp_off_id")).fetchall()
            self.assertEqual(len(co_rows), 1)
            self.assertEqual(co_rows[0][0], 'CO001')
            self.assertEqual(co_rows[0][1], 'APPROVED')
            self.assertEqual(co_rows[0][2], 'E002')
            self.assertIsNone(co_rows[0][3])

        # 2. Database-level FK RESTRICT check
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                # Insert a temporary user
                u_id = conn.execute(text("""
                    INSERT INTO app_users (username, email, hashed_password, role)
                    VALUES ('TestApproverUser', 'approver.test@datastraw.in', 'hash', 'OPERATIONS_MANAGER')
                    RETURNING user_id
                """)).scalar()

                # Link to a temporary leave request
                conn.execute(text("""
                    INSERT INTO leave_requests (leave_request_id, employee_id, start_date, end_date, leave_type, status, approved_by_user_id, decided_at, approver_snapshot)
                    VALUES ('LR_TEST_RESTRICT', 'E001', '2028-01-01', '2028-01-02', 'PLANNED', 'APPROVED', :uid, NOW(), 'TestApproverUser (OPERATIONS_MANAGER)')
                """), {"uid": u_id})

                # Attempting to delete the user must raise IntegrityError due to RESTRICT
                with self.assertRaises(IntegrityError):
                    conn.execute(text("DELETE FROM app_users WHERE user_id = :uid"), {"uid": u_id})
            finally:
                trans.rollback()

    def test_10_all_27_current_tables_verified_including_migrations(self):
        """Verify all 27 current PostgreSQL tables including Phase 1 weekly-off enhancements and alembic_version."""
        expected_exact_tables = {
            "employees": 30,
            "pods": 4,
            "brands": 20,
            "processes": 4,
            "employee_assignments": 368,
            "employee_qualifications": 120,
            "process_working_rules": 80,
            "coverage_requirements": 80,
            "weekly_off_policies": 30,
            "weekly_off_policy_days": 0,
            "scheduling_defaults": 1,
            "employee_preferences": 30,
            "public_holidays": 24,
            "employee_availability": 2,
            "comp_offs": 1,
            "shifts": 3,
            "employee_capacity": 30,
            "app_users": 3,
            "alembic_version": 1,
        }
        expected_min_tables = {
            "leave_requests": 2,
            "roster_runs": 0,
            "roster_assignments": 0,
            "roster_conflicts": 0,
            "roster_approvals": 0,
            "roster_change_logs": 0,
            "roster_day_schedules": 0,
            "roster_replacement_off_obligations": 0,
        }
        expected_all_keys = set(expected_exact_tables.keys()) | set(expected_min_tables.keys())
        insp = inspect(engine)
        actual_tables = set(insp.get_table_names())
        self.assertEqual(actual_tables, expected_all_keys)
        self.assertEqual(len(actual_tables), 27)

        with engine.connect() as conn:
            for table_name, expected_count in expected_exact_tables.items():
                actual_count = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar()
                self.assertEqual(
                    actual_count,
                    expected_count,
                    f"Row count mismatch for table '{table_name}': expected {expected_count}, got {actual_count}",
                )
            for table_name, min_count in expected_min_tables.items():
                actual_count = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar()
                self.assertGreaterEqual(
                    actual_count,
                    min_count,
                    f"Row count too low for table '{table_name}': expected >= {min_count}, got {actual_count}",
                )

            alembic_rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            self.assertEqual(alembic_rev, "0008_weekly_off_and_pref_groups")

            wop_cols = {c["name"]: c for c in insp.get_columns("weekly_off_policies")}
            self.assertIn("max_offs_per_week", wop_cols)
            self.assertTrue(wop_cols["max_offs_per_week"]["nullable"])

            sd_cols = {c["name"] for c in insp.get_columns("scheduling_defaults")}
            self.assertTrue(
                {
                    "default_id",
                    "default_min_offs_per_week",
                    "default_max_offs_per_week",
                    "default_weekly_off_policy_type",
                    "updated_at",
                }.issubset(sd_cols)
            )

            pref_cols = {c["name"]: c for c in insp.get_columns("employee_preferences")}
            self.assertIn("preference_group_id", pref_cols)
            self.assertTrue(pref_cols["preference_group_id"]["nullable"])
            self.assertIn("preference_rank", pref_cols)
            self.assertFalse(pref_cols["preference_rank"]["nullable"])

            appr_cols = {c["name"] for c in insp.get_columns("roster_approvals")}
            self.assertTrue(
                {
                    "pod_id",
                    "submission_round",
                    "submitted_by_user_id",
                    "submitted_by_snapshot",
                    "submitted_at",
                    "created_at",
                    "approver_user_id",
                    "approver_snapshot",
                }.issubset(appr_cols)
            )

            # Verify Migration 0003, 0004, 0005 & 0006 columns/constraints across roster tables
            rds_cols = {c["name"] for c in insp.get_columns("roster_day_schedules")}
            self.assertTrue(
                {"day_schedule_id", "roster_run_id", "employee_id", "work_date", "status", "shift_id", "assigned_hours", "created_at"}.issubset(rds_cols)
            )
            rr_cols = {c["name"] for c in insp.get_columns("roster_runs")}
            self.assertTrue(
                {"created_by_user_id", "lease_token", "lease_owner_id", "lease_expires_at", "heartbeat_at", "execution_attempt_id"}.issubset(rr_cols)
            )
            ra_cols = {c["name"]: c for c in insp.get_columns("roster_assignments")}
            self.assertIn("assignment_role", ra_cols)
            self.assertTrue(ra_cols["assignment_role"]["nullable"])
            ra_checks = {c["name"]: c["sqltext"] for c in insp.get_check_constraints("roster_assignments")}
            self.assertIn("ck_roster_assignments_assignment_role", ra_checks)
            self.assertIn("PRIMARY", ra_checks["ck_roster_assignments_assignment_role"])
            self.assertIn("BACKUP", ra_checks["ck_roster_assignments_assignment_role"])
            self.assertIn("TEMPORARY", ra_checks["ck_roster_assignments_assignment_role"])

            rep_cols = {c["name"] for c in insp.get_columns("roster_replacement_off_obligations")}
            self.assertTrue(
                {
                    "obligation_id",
                    "origin_roster_run_id",
                    "roster_run_id",
                    "employee_id",
                    "holiday_date",
                    "holiday_id",
                    "holiday_name",
                    "status",
                    "selected_replacement_date",
                    "resolved_by_user_id",
                    "resolved_at",
                }.issubset(rep_cols)
            )
            rep_fks_by_col = {
                tuple(fk["constrained_columns"]): fk["options"].get("ondelete")
                for fk in insp.get_foreign_keys("roster_replacement_off_obligations")
            }
            self.assertEqual(rep_fks_by_col.get(("origin_roster_run_id",)), "RESTRICT")
            self.assertEqual(rep_fks_by_col.get(("roster_run_id",)), "RESTRICT")
            self.assertEqual(rep_fks_by_col.get(("employee_id",)), "RESTRICT")
            self.assertEqual(rep_fks_by_col.get(("resolved_by_user_id",)), "RESTRICT")
            self.assertEqual(rep_fks_by_col.get(("resolved_by_employee_id",)), "SET NULL")
            self.assertEqual(rep_fks_by_col.get(("holiday_id",)), "SET NULL")


if __name__ == "__main__":
    unittest.main()

