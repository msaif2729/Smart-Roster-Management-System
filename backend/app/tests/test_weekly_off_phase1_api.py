"""Phase 1 tests: weekly-off min/max bounds, global defaults, preference groups/ranks,
override precedence, RBAC, backward CRUD compatibility, and Alembic 0008 upgrade/downgrade.
"""
import os
import unittest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.auth import AppUser

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ALEMBIC_INI = os.path.join(BACKEND_DIR, "alembic.ini")


class TestWeeklyOffPhase1Enhancements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        with SessionLocal() as db:
            for uname, uemail, urole in [
                ("admin", "admin@datastraw.in", "ADMIN"),
                ("ops_manager", "ops@datastraw.in", "OPERATIONS_MANAGER"),
                ("pod_lead", "podlead@datastraw.in", "POD_LEAD"),
            ]:
                if not db.query(AppUser).filter(AppUser.username == uname).first():
                    db.add(
                        AppUser(
                            username=uname,
                            email=uemail,
                            hashed_password=hash_password("DataStraw@2026"),
                            role=urole,
                            is_active=True,
                        )
                    )
                    db.commit()

        cls.admin_headers = {"Authorization": f"Bearer {create_access_token(subject='admin', role='ADMIN')}"}
        cls.ops_headers = {"Authorization": f"Bearer {create_access_token(subject='ops_manager', role='OPERATIONS_MANAGER')}"}
        cls.pod_headers = {"Authorization": f"Bearer {create_access_token(subject='pod_lead', role='POD_LEAD')}"}

    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def test_01_global_defaults_retrieval_update_and_validation(self):
        """Global defaults default to min=1, max=2, FLEXIBLE and enforce 0 <= min <= max <= 7."""
        res = self.client.get("/api/v1/weekly-off-policies/defaults", headers=self.ops_headers)
        self.assertEqual(res.status_code, 200)
        orig = res.json()
        self.assertEqual(orig["default_min_offs_per_week"], 1)
        self.assertEqual(orig["default_max_offs_per_week"], 2)
        self.assertEqual(orig["default_weekly_off_policy_type"], "FLEXIBLE")

        try:
            # Invalid: max < min (explicit)
            bad1 = self.client.put(
                "/api/v1/weekly-off-policies/defaults",
                json={"default_min_offs_per_week": 3, "default_max_offs_per_week": 2},
                headers=self.admin_headers,
            )
            self.assertEqual(bad1.status_code, 422)

            # Invalid: partial update makes existing min (1) > new max (0)
            bad2 = self.client.put(
                "/api/v1/weekly-off-policies/defaults",
                json={"default_max_offs_per_week": 0},
                headers=self.admin_headers,
            )
            self.assertEqual(bad2.status_code, 422)

            # Valid update
            ok = self.client.put(
                "/api/v1/weekly-off-policies/defaults",
                json={"default_min_offs_per_week": 1, "default_max_offs_per_week": 3},
                headers=self.ops_headers,
            )
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.json()["default_max_offs_per_week"], 3)
        finally:
            self.client.put(
                "/api/v1/weekly-off-policies/defaults",
                json={
                    "default_min_offs_per_week": orig["default_min_offs_per_week"],
                    "default_max_offs_per_week": orig["default_max_offs_per_week"],
                    "default_weekly_off_policy_type": orig["default_weekly_off_policy_type"],
                },
                headers=self.admin_headers,
            )

    def test_02_employee_override_precedence_vs_global_default_inheritance(self):
        """Explicit employee policies override global defaults; employees without active policy inherit them."""
        # Baseline: E001 has WOP001 (min=1, explicit max=None -> inherits global max=2 while marked EMPLOYEE_OVERRIDE)
        res_eff = self.client.get(
            "/api/v1/weekly-off-policies/effective?employee_id=E001&as_of_date=2026-12-15",
            headers=self.ops_headers,
        )
        self.assertEqual(res_eff.status_code, 200)
        eff = res_eff.json()[0]
        self.assertEqual(eff["source"], "EMPLOYEE_OVERRIDE")
        self.assertEqual(eff["weekly_off_policy_id"], "WOP001")
        self.assertEqual(eff["min_offs_per_week"], 1)
        self.assertEqual(eff["max_offs_per_week"], 2)
        self.assertIsNone(eff["explicit_max_offs_per_week"])
        self.assertTrue(eff["inherited_max_from_global"])

        try:
            # Explicit employee max override (max=1 overrides global default max=2)
            up_max = self.client.put(
                "/api/v1/weekly-off-policies/WOP001",
                json={"max_offs_per_week": 1},
                headers=self.admin_headers,
            )
            self.assertEqual(up_max.status_code, 200)
            eff_override = self.client.get(
                "/api/v1/weekly-off-policies/effective?employee_id=E001&as_of_date=2026-12-15",
                headers=self.ops_headers,
            ).json()[0]
            self.assertEqual(eff_override["source"], "EMPLOYEE_OVERRIDE")
            self.assertEqual(eff_override["max_offs_per_week"], 1)
            self.assertEqual(eff_override["explicit_max_offs_per_week"], 1)
            self.assertFalse(eff_override["inherited_max_from_global"])

            # Temporarily deactivate WOP001 -> E001 must inherit global defaults
            deact = self.client.put(
                "/api/v1/weekly-off-policies/WOP001",
                json={"is_active": False},
                headers=self.admin_headers,
            )
            self.assertEqual(deact.status_code, 200)
            eff_global = self.client.get(
                "/api/v1/weekly-off-policies/effective?employee_id=E001&as_of_date=2026-12-15",
                headers=self.ops_headers,
            ).json()[0]
            self.assertEqual(eff_global["source"], "GLOBAL_DEFAULT")
            self.assertIsNone(eff_global["weekly_off_policy_id"])
            self.assertEqual(eff_global["min_offs_per_week"], 1)
            self.assertEqual(eff_global["max_offs_per_week"], 2)
            self.assertEqual(eff_global["policy_type"], "FLEXIBLE")
        finally:
            self.client.put(
                "/api/v1/weekly-off-policies/WOP001",
                json={"is_active": True, "offs_per_week": 1, "max_offs_per_week": None, "policy_type": "FLEXIBLE", "fixed_weekdays": []},
                headers=self.admin_headers,
            )

    def test_03_min_max_and_fixed_vs_flexible_validation(self):
        """Enforce min/max bounds and FIXED/FLEXIBLE weekday rules at API and DB levels."""
        # Create FLEXIBLE with explicit min=1, max=2
        res_create = self.client.post(
            "/api/v1/weekly-off-policies",
            json={
                "employee_id": "E002",
                "offs_per_week": 1,
                "max_offs_per_week": 2,
                "policy_type": "FLEXIBLE",
                "effective_from": "2028-01-01",
                "effective_to": "2028-12-31",
                "is_active": True,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(res_create.status_code, 201)
        wop_id = res_create.json()["weekly_off_policy_id"]

        try:
            # Invalid partial update: max < existing min
            self.assertEqual(
                self.client.put(
                    f"/api/v1/weekly-off-policies/{wop_id}",
                    json={"max_offs_per_week": 0},
                    headers=self.admin_headers,
                ).status_code,
                422,
            )
            # Invalid partial update: new min > existing max (2)
            self.assertEqual(
                self.client.put(
                    f"/api/v1/weekly-off-policies/{wop_id}",
                    json={"offs_per_week": 3},
                    headers=self.admin_headers,
                ).status_code,
                422,
            )
            # Invalid: FLEXIBLE with fixed_weekdays
            self.assertEqual(
                self.client.put(
                    f"/api/v1/weekly-off-policies/{wop_id}",
                    json={"policy_type": "FLEXIBLE", "fixed_weekdays": [6]},
                    headers=self.admin_headers,
                ).status_code,
                422,
            )
            # Invalid: FIXED without fixed_weekdays or mismatched count
            self.assertEqual(
                self.client.put(
                    f"/api/v1/weekly-off-policies/{wop_id}",
                    json={"policy_type": "FIXED", "offs_per_week": 2, "fixed_weekdays": [6]},
                    headers=self.admin_headers,
                ).status_code,
                422,
            )
            # Valid FIXED with 1 fixed day and max_offs_per_week=2
            ok_fixed = self.client.put(
                f"/api/v1/weekly-off-policies/{wop_id}",
                json={"policy_type": "FIXED", "offs_per_week": 1, "max_offs_per_week": 2, "fixed_weekdays": [6]},
                headers=self.admin_headers,
            )
            self.assertEqual(ok_fixed.status_code, 200)
            self.assertEqual(ok_fixed.json()["fixed_weekdays"], [6])
            self.assertEqual(ok_fixed.json()["max_offs_per_week"], 2)
        finally:
            self.client.delete(f"/api/v1/weekly-off-policies/{wop_id}", headers=self.admin_headers)

        # Verify DB CHECK constraint rejects max_offs_per_week < offs_per_week directly
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                with self.assertRaises(IntegrityError):
                    conn.execute(
                        text(
                            "INSERT INTO weekly_off_policies "
                            "(weekly_off_policy_id, employee_id, offs_per_week, max_offs_per_week, policy_type, effective_from, is_active) "
                            "VALUES ('WOP999', 'E001', 2, 1, 'FLEXIBLE', '2029-01-01', TRUE)"
                        )
                    )
            finally:
                trans.rollback()

    def test_04_preference_grouping_ranking_and_compatibility(self):
        """Support preference_group_id & preference_rank while preserving PRF001-PRF030."""
        # Existing 30 preferences default to preference_group_id=None, preference_rank=1
        existing = self.client.get("/api/v1/employee-preferences", headers=self.ops_headers).json()
        self.assertEqual(len(existing), 30)
        self.assertTrue(all(p["preference_group_id"] is None and p["preference_rank"] == 1 for p in existing))

        # Invalid: preference_rank > 1 without preference_group_id
        bad_rank = self.client.post(
            "/api/v1/employee-preferences",
            json={
                "employee_id": "E003",
                "preference_type": "PREFERRED_OFF",
                "weekday": 5,
                "preference_rank": 2,
                "weight": 20,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(bad_rank.status_code, 422)

        created_ids = []
        try:
            p1 = self.client.post(
                "/api/v1/employee-preferences",
                json={
                    "employee_id": "E003",
                    "preference_type": "PREFERRED_OFF",
                    "weekday": 6,
                    "preference_group_id": "GRP_E003_WKND",
                    "preference_rank": 1,
                    "weight": 40,
                },
                headers=self.admin_headers,
            )
            self.assertEqual(p1.status_code, 201)
            created_ids.append(p1.json()["preference_id"])

            p2 = self.client.post(
                "/api/v1/employee-preferences",
                json={
                    "employee_id": "E003",
                    "preference_type": "PREFERRED_OFF",
                    "weekday": 5,
                    "preference_group_id": "GRP_E003_WKND",
                    "preference_rank": 2,
                    "weight": 30,
                },
                headers=self.admin_headers,
            )
            self.assertEqual(p2.status_code, 201)
            created_ids.append(p2.json()["preference_id"])

            # Filter by preference_group_id returns ordered rank 1 then rank 2 for OPS_MANAGER; POD_LEAD denied
            self.assertEqual(
                self.client.get(
                    "/api/v1/employee-preferences?preference_group_id=GRP_E003_WKND",
                    headers=self.pod_headers,
                ).status_code,
                403,
            )
            grp = self.client.get(
                "/api/v1/employee-preferences?preference_group_id=GRP_E003_WKND",
                headers=self.ops_headers,
            )
            self.assertEqual(grp.status_code, 200)
            items = grp.json()
            self.assertEqual([x["preference_rank"] for x in items], [1, 2])
            self.assertEqual([x["weekday"] for x in items], [6, 5])

            # Partial PUT removing group while rank==2 fails 422
            bad_put = self.client.put(
                f"/api/v1/employee-preferences/{created_ids[1]}",
                json={"preference_group_id": None},
                headers=self.admin_headers,
            )
            self.assertEqual(bad_put.status_code, 422)
        finally:
            for pid in created_ids:
                self.client.delete(f"/api/v1/employee-preferences/{pid}", headers=self.admin_headers)

    def test_05_new_endpoints_rbac_permissions(self):
        """Verify 401 unauthenticated, 403 for legacy POD_LEAD, 200 for ADMIN/OPS_MANAGER."""
        self.assertEqual(self.client.get("/api/v1/weekly-off-policies/defaults").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/weekly-off-policies/effective").status_code, 401)
        self.assertEqual(self.client.put("/api/v1/weekly-off-policies/defaults", json={"default_max_offs_per_week": 2}).status_code, 401)

        self.assertEqual(self.client.get("/api/v1/weekly-off-policies/defaults", headers=self.pod_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/weekly-off-policies/effective", headers=self.pod_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/weekly-off-policies/defaults", headers=self.ops_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/weekly-off-policies/effective", headers=self.admin_headers).status_code, 200)
        self.assertEqual(
            self.client.put(
                "/api/v1/weekly-off-policies/defaults",
                json={"default_max_offs_per_week": 2},
                headers=self.pod_headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.put(
                "/api/v1/weekly-off-policies/defaults",
                json={"default_max_offs_per_week": 2},
                headers=self.ops_headers,
            ).status_code,
            200,
        )

    def test_06_migration_0008_downgrade_and_upgrade_preserves_data(self):
        """Alembic downgrade 0008 -> 0007 and upgrade -> 0008 cleanly preserves WOP001-030 and PRF001-030."""
        engine.dispose()
        cfg = Config(ALEMBIC_INI)
        cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
        try:
            command.downgrade(cfg, "0007_add_approval_pod_round")
            insp_down = inspect(engine)
            self.assertNotIn("scheduling_defaults", insp_down.get_table_names())
            self.assertNotIn("max_offs_per_week", {c["name"] for c in insp_down.get_columns("weekly_off_policies")})
            self.assertNotIn("preference_group_id", {c["name"] for c in insp_down.get_columns("employee_preferences")})
        finally:
            command.upgrade(cfg, "head")

        insp_up = inspect(engine)
        self.assertIn("scheduling_defaults", insp_up.get_table_names())
        self.assertIn("max_offs_per_week", {c["name"] for c in insp_up.get_columns("weekly_off_policies")})
        self.assertIn("preference_group_id", {c["name"] for c in insp_up.get_columns("employee_preferences")})
        with engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM weekly_off_policies")).scalar(), 30)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM employee_preferences")).scalar(), 30)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM scheduling_defaults")).scalar(), 1)
            self.assertEqual(conn.execute(text("SELECT version_num FROM alembic_version")).scalar(), "0008_weekly_off_and_pref_groups")


if __name__ == "__main__":
    unittest.main()
