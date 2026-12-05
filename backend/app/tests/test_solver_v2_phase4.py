"""Focused Phase 4 tests for V2 Result Mapping and Transactional Persistence Integration."""

import copy
from datetime import date
import json
import os
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.roster import (
    RosterAssignment,
    RosterConflict,
    RosterDaySchedule,
    RosterReplacementOffObligation,
    RosterRun,
)
from app.models.scheduling import CompOff
from app.schemas.roster_schemas import RosterGenerationRequest
from app.solver.run_reader import get_roster_run_detail
from app.solver_v2.cp_solver import V2SolverConfig, solve_v2_roster
from app.solver_v2.data_loader import load_v2_scheduling_data
from app.solver_v2.mapper import map_v2_roster_result
from app.solver_v2.orchestrator import (
    V2InvalidRosterPersistenceError,
    generate_v2_roster_workflow,
    persist_v2_mapped_roster_run,
)
from app.solver_v2.validator import validate_v2_roster_solution
from app.tests.test_solver_v2_phase2 import (
    _add_assignment,
    _add_open_rule_and_coverage,
    _make_minimal_data,
)


class TestSolverV2Phase4MappingAndPersistence(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db_url = os.environ.get(
            "DATASTRAW_V2_TEST_DB_URL",
            "postgresql+psycopg2://postgres:saif2729@localhost:5432/datastraw_roster_v2_dev",
        )
        cls.engine = create_engine(cls.db_url)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def _cleanup_test_runs(self, db: Session, run_ids: list[int]) -> None:
        if not run_ids:
            return
        db.execute(
            delete(RosterReplacementOffObligation).filter(
                RosterReplacementOffObligation.origin_roster_run_id.in_(run_ids)
                | RosterReplacementOffObligation.roster_run_id.in_(run_ids)
            )
        )
        db.execute(delete(RosterRun).filter(RosterRun.roster_run_id.in_(run_ids)))
        db.commit()

    def test_01_valid_strict_mapping_and_invalid_strict_rejected_before_db(self) -> None:
        """Valid STRICT maps cleanly to MappedRosterResult; invalid STRICT is rejected before DB writes."""
        dates = [date(2026, 12, d) for d in range(7, 14)]
        data = _make_minimal_data(dates, num_emps=2)
        _add_assignment(data, "A1", "E001", "B001", "P001")
        _add_assignment(data, "A2", "E002", "B001", "P001")
        _add_open_rule_and_coverage(data, "B001", "P001", 1, 1, 3.0)

        res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
        val = validate_v2_roster_solution(data, res, V2SolverConfig(mode="STRICT"))
        mapped, extra_notes = map_v2_roster_result(data, res, val)

        self.assertEqual(mapped.recommended_run_status, "OPTIMAL")
        self.assertTrue(mapped.is_valid)
        self.assertTrue(mapped.is_publishable)
        self.assertEqual(mapped.summary.total_day_schedules, 14)
        self.assertEqual(mapped.summary.total_assignments, 7)
        self.assertEqual(mapped.summary.primary_assignments, 7)
        self.assertEqual(mapped.summary.backup_assignments, 0)
        self.assertEqual(extra_notes["solve_calls"], 1)

        # Now spoof a broken solution (unvalidated or failing validation) -> MUST be rejected before persistence
        broken_res = copy.deepcopy(res)
        broken_res.day_schedules.pop()
        broken_val = validate_v2_roster_solution(data, broken_res, V2SolverConfig(mode="STRICT"))
        broken_mapped, _ = map_v2_roster_result(data, broken_res, broken_val)
        self.assertFalse(broken_mapped.is_valid)
        self.assertFalse(broken_mapped.is_publishable)

        with Session(self.engine) as db:
            with self.assertRaises(V2InvalidRosterPersistenceError):
                persist_v2_mapped_roster_run(db, broken_mapped)

            # Even forcing recommended_run_status='OPTIMAL' on an invalid result must still fail
            spoof_mapped = copy.deepcopy(broken_mapped)
            spoof_mapped.recommended_run_status = "OPTIMAL"
            with self.assertRaises(V2InvalidRosterPersistenceError):
                persist_v2_mapped_roster_run(db, spoof_mapped)

            # Unvalidated candidate must fail
            unval_mapped, _ = map_v2_roster_result(data, res, None)
            with self.assertRaises(V2InvalidRosterPersistenceError):
                persist_v2_mapped_roster_run(db, unval_mapped)

            self.assertEqual(db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), 0)

    def test_02_controlled_v2_dev_persistence_sep_and_dec_2026(self) -> None:
        """Persist Sep & Dec 2026 V2 STRICT runs in datastraw_roster_v2_dev, inspect DB + run_reader, then clean up."""
        created_ids: list[int] = []
        with Session(self.engine) as db:
            self.assertEqual(db.execute(text("SELECT current_database()")).scalar_one(), "datastraw_roster_v2_dev")
            comp_off_before = db.execute(select(CompOff)).all()
            try:
                for yr, mo, exp_days, exp_emp, exp_hol_date in [
                    (2026, 9, 30, "E025", date(2026, 9, 14)),
                    (2026, 12, 31, "E028", date(2026, 12, 25)),
                ]:
                    req = RosterGenerationRequest(
                        year=yr,
                        month=mo,
                        mode="STRICT",
                        region_code="IN-MH",
                        roster_name=f"V2 Phase4 Controlled Test {yr}-{mo:02d}",
                    )
                    resp = generate_v2_roster_workflow(db, req)
                    created_ids.append(resp.roster_run_id)

                    self.assertTrue(resp.persisted)
                    self.assertIsNone(resp.published_at)
                    self.assertEqual(resp.recommended_run_status, "OPTIMAL")
                    self.assertTrue(resp.is_valid)
                    self.assertFalse(resp.is_publishable)
                    self.assertEqual(resp.validation_status, "PASSED_WITH_WARNINGS")

                    run_row = db.get(RosterRun, resp.roster_run_id)
                    self.assertIsNotNone(run_row)
                    self.assertIsNone(run_row.published_at)
                    self.assertEqual(run_row.status, "OPTIMAL")
                    notes = json.loads(run_row.notes or "{}")
                    self.assertEqual(notes.get("solver_engine"), "v2")
                    self.assertEqual(notes.get("solve_calls"), 1)
                    self.assertIn("v2_preference_outcomes", notes)

                    sched_cnt = db.execute(
                        text("SELECT count(*) FROM roster_day_schedules WHERE roster_run_id = :rid"),
                        {"rid": resp.roster_run_id},
                    ).scalar_one()
                    self.assertEqual(sched_cnt, 30 * exp_days)

                    asg_roles = db.execute(
                        text("SELECT assignment_role, count(*) FROM roster_assignments WHERE roster_run_id = :rid GROUP BY 1"),
                        {"rid": resp.roster_run_id},
                    ).fetchall()
                    self.assertEqual(len(asg_roles), 1)
                    self.assertEqual(asg_roles[0][0], "PRIMARY")
                    self.assertEqual(asg_roles[0][1], len(resp.assignments))

                    # Verify replacement-off obligation persisted as PENDING_MANAGER_SELECTION
                    # Note: December inherits September's unresolved E025 obligation (is_carried_over=True)
                    # alongside December's new E028 obligation when both runs exist in sequence!
                    obs = db.scalars(
                        select(RosterReplacementOffObligation)
                        .filter(RosterReplacementOffObligation.roster_run_id == resp.roster_run_id)
                        .order_by(RosterReplacementOffObligation.holiday_date.asc())
                    ).all()
                    if mo == 9:
                        self.assertEqual(len(obs), 1)
                        self.assertEqual(obs[0].employee_id, exp_emp)
                        self.assertEqual(obs[0].holiday_date, exp_hol_date)
                        self.assertFalse(obs[0].is_carried_over)
                        self.assertEqual(obs[0].status, "PENDING_MANAGER_SELECTION")
                        self.assertEqual(obs[0].origin_roster_run_id, resp.roster_run_id)
                    else:
                        self.assertEqual(len(obs), 2)
                        carried, current = obs[0], obs[1]
                        self.assertEqual((carried.employee_id, carried.holiday_date), ("E025", date(2026, 9, 14)))
                        self.assertTrue(carried.is_carried_over)
                        self.assertEqual(carried.origin_roster_run_id, created_ids[0])
                        self.assertEqual(carried.status, "PENDING_MANAGER_SELECTION")
                        self.assertEqual((current.employee_id, current.holiday_date), (exp_emp, exp_hol_date))
                        self.assertFalse(current.is_carried_over)
                        self.assertEqual(current.origin_roster_run_id, resp.roster_run_id)
                        self.assertEqual(current.status, "PENDING_MANAGER_SELECTION")

                    # Verify unmet weekly-off preference outcomes & reasons persisted cleanly
                    unmet_pref_conflicts = db.scalars(
                        select(RosterConflict).filter(
                            RosterConflict.roster_run_id == resp.roster_run_id,
                            RosterConflict.conflict_code == "PREFERENCE_OFF_UNMET",
                        )
                    ).all()
                    self.assertGreater(len(unmet_pref_conflicts), 0)
                    self.assertTrue(all("unmet:" in c.message for c in unmet_pref_conflicts))
                    pref_notes = notes["v2_preference_outcomes"]
                    self.assertEqual(len(pref_notes), 10)
                    self.assertTrue(any(p["unsatisfied_reasons"] for p in pref_notes))

                    # Note: get_roster_run_detail preserves unacknowledged cold-start non-publishability
                    detail = get_roster_run_detail(db, resp.roster_run_id)
                    self.assertEqual(detail.roster_run_id, resp.roster_run_id)
                    self.assertFalse(detail.is_publishable)
                    self.assertEqual(detail.summary.total_day_schedules, 30 * exp_days)
                    self.assertEqual(detail.summary.pending_replacement_offs_count, 1 if mo == 9 else 2)

                # Never auto-create comp-offs
                self.assertEqual(len(db.execute(select(CompOff)).all()), len(comp_off_before))
            finally:
                self._cleanup_test_runs(db, created_ids)
                self.assertEqual(db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), 0)

    def test_03_transaction_rollback_leaves_zero_partial_rows(self) -> None:
        """If DB commit raises during V2 persistence, entire transaction rolls back atomically."""
        with Session(self.engine) as db:
            data = load_v2_scheduling_data(db, 2026, 9, "IN-MH")
            res = solve_v2_roster(data, V2SolverConfig(mode="STRICT"))
            val = validate_v2_roster_solution(data, res, V2SolverConfig(mode="STRICT"))
            mapped, extra_notes = map_v2_roster_result(data, res, val)
            self.assertEqual(len(mapped.replacement_off_requirements), 1)
            self.assertGreater(len(mapped.conflicts), 0)

            # Reject core metadata overwrite in extra_notes before committing
            with self.assertRaises(ValueError):
                persist_v2_mapped_roster_run(
                    db,
                    mapped,
                    solver_config=V2SolverConfig(mode="STRICT"),
                    extra_notes={"is_publishable": False},
                )

            with patch.object(db, "commit", side_effect=IntegrityError("stmt", {}, Exception("boom"))):
                with self.assertRaises(IntegrityError):
                    persist_v2_mapped_roster_run(
                        db,
                        mapped,
                        solver_config=V2SolverConfig(mode="STRICT"),
                        extra_notes=extra_notes,
                    )

            self.assertEqual(db.execute(text("SELECT count(*) FROM roster_runs")).scalar_one(), 0)
            self.assertEqual(db.execute(text("SELECT count(*) FROM roster_day_schedules")).scalar_one(), 0)
            self.assertEqual(db.execute(text("SELECT count(*) FROM roster_assignments")).scalar_one(), 0)
            self.assertEqual(db.execute(text("SELECT count(*) FROM roster_conflicts")).scalar_one(), 0)
            self.assertEqual(db.execute(text("SELECT count(*) FROM roster_replacement_off_obligations")).scalar_one(), 0)
