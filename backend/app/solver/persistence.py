"""PostgreSQL Persistence Service for Module 3 Generated Rosters (Step 9).

Atomically persists mapped roster runs and pre-solver blocked attempts into
the existing PostgreSQL schema:
- `roster_runs`
- `roster_day_schedules`
- `roster_assignments`
- `roster_conflicts`

Design Guarantees:
- Strictly transactional: uses flush + commit with rollback on any error so
  partial/orphan rows are never left in PostgreSQL.
- Reuses existing tables, columns, and physical check/FK constraints without
  altering schema or auto-publishing rosters (`published_at` always NULL).
- Preserves pending replacement weekly-off requirements cleanly inside
  structured `roster_runs.notes` JSON without inserting into `comp_offs`.
- Repeated generation requests always create separate `roster_runs` rows.
"""

from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
import json
from typing import Any, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roster import (
    RosterAssignment,
    RosterConflict,
    RosterDaySchedule,
    RosterReplacementOffObligation,
    RosterRun,
)
from app.models.scheduling import PublicHoliday
from app.solver.boundary_context import serialize_prior_month_context
from app.solver.pre_solver_validator import PreSolverValidationResult
from app.solver.result_mapper import MAX_CONFLICT_CODE_LENGTH, MappedRosterResult


# =============================================================================
# HELPERS
# =============================================================================

def _json_default(obj: Any) -> Any:
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, set):
        return sorted(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _build_run_notes_json(
    mapped: MappedRosterResult,
    region_code: str,
    pre_solver_result: Optional[PreSolverValidationResult],
    model_config: Optional[Any] = None,
    prior_context: Optional[Dict[str, Any]] = None,
    solver_engine: Optional[str] = None,
    extra_notes: Optional[Dict[str, Any]] = None,
) -> str:
    """Serialize validation status, publishability metadata, ledgers, and pending replacements."""
    payload = {
        "region_code": region_code,
        "pre_solver_valid": pre_solver_result.is_valid if pre_solver_result is not None else True,
        "validation_status": mapped.validation_status,
        "independent_validation_completed": mapped.independent_validation_completed,
        "is_valid": mapped.is_valid,
        "is_publishable": mapped.is_publishable,
        "publishability_reason": mapped.publishability_reason,
        "solver_feasible": mapped.solver_feasible,
        "solver_optimal": mapped.solver_optimal,
        "stage_results": [asdict(s) for s in mapped.stage_results],
        "solver_statistics": asdict(mapped.solver_statistics),
        "summary": asdict(mapped.summary),
        "replacement_off_requirements": [
            asdict(r) for r in mapped.replacement_off_requirements
        ],
        "weekly_off_ledgers": {
            emp_id: {
                "prior_carry_forward_sevenths": l.prior_carry_forward_sevenths,
                "current_period_accrual_sevenths": l.current_period_accrual_sevenths,
                "total_accrued_sevenths": l.total_accrued_sevenths,
                "remaining_required_offs": l.remaining_required_offs,
                "fixed_absorbed_adjustment": l.fixed_absorbed_adjustment,
                "pending_replacement_offs_count": l.pending_replacement_offs_count,
                "post_replacement_fractional_balance_sevenths": l.post_replacement_fractional_balance_sevenths,
                "ending_fractional_balance_sevenths": l.ending_fractional_balance_sevenths,
            }
            for emp_id, l in mapped.weekly_off_ledgers.items()
        },
    }
    if solver_engine is not None:
        payload["solver_engine"] = solver_engine
    if model_config is not None:
        payload["model_config"] = asdict(model_config)
    if prior_context:
        payload["prior_month_context"] = serialize_prior_month_context(prior_context)
    if extra_notes:
        conflicting_keys = sorted(k for k in extra_notes.keys() if k in payload)
        if conflicting_keys:
            raise ValueError(
                f"extra_notes cannot overwrite core run metadata key(s): {conflicting_keys}"
            )
        payload.update(extra_notes)
    return json.dumps(payload, default=_json_default)


def _to_decimal(val: Optional[float], scale: int = 2) -> Optional[Decimal]:
    if val is None:
        return None
    return Decimal(str(round(float(val), scale)))


# =============================================================================
# TRANSACTIONAL PERSISTENCE FUNCTIONS
# =============================================================================

def persist_mapped_roster_run(
    db: Session,
    mapped: MappedRosterResult,
    region_code: str = "IN-MH",
    roster_name: Optional[str] = None,
    created_by_user_id: Optional[int] = None,
    created_by_employee_id: Optional[str] = None,
    pre_solver_result: Optional[PreSolverValidationResult] = None,
    model_config: Optional[Any] = None,
    prior_context: Optional[Dict[str, Any]] = None,
    solver_engine: Optional[str] = None,
    extra_notes: Optional[Dict[str, Any]] = None,
) -> RosterRun:
    """Persist a complete mapped roster generation attempt atomically in one DB transaction."""
    resolved_name = (
        roster_name.strip()
        if roster_name and roster_name.strip()
        else f"Roster {mapped.year}-{mapped.month:02d} ({mapped.mode})"
    )[:150]

    # Enforce strict publishability invariant before saving: never auto-publish
    is_publishable = (
        mapped.is_publishable
        and mapped.mode == "STRICT"
        and mapped.is_valid
        and mapped.independent_validation_completed
    )
    if is_publishable != mapped.is_publishable:
        mapped.is_publishable = is_publishable

    try:
        run_row = RosterRun(
            roster_name=resolved_name,
            roster_month=date(mapped.year, mapped.month, 1),
            mode=mapped.mode,
            status=mapped.recommended_run_status,
            solver_status=mapped.solver_status,
            objective_value=_to_decimal(mapped.objective_value, scale=4),
            solver_time_seconds=_to_decimal(mapped.runtime_seconds, scale=3),
            created_by=created_by_employee_id,
            created_by_user_id=created_by_user_id,
            published_at=None,
            notes=_build_run_notes_json(
                mapped,
                region_code,
                pre_solver_result,
                model_config=model_config,
                prior_context=prior_context,
                solver_engine=solver_engine,
                extra_notes=extra_notes,
            ),
        )
        db.add(run_row)
        db.flush()  # Populate run_row.roster_run_id inside transaction

        schedule_rows: List[RosterDaySchedule] = [
            RosterDaySchedule(
                roster_run_id=run_row.roster_run_id,
                employee_id=ds.employee_id,
                work_date=ds.work_date,
                status=ds.status,
                shift_id=ds.shift_id,
                assigned_hours=_to_decimal(ds.assigned_hours, scale=2) or Decimal("0.00"),
            )
            for ds in mapped.day_schedules
        ]
        if schedule_rows:
            db.add_all(schedule_rows)

        assignment_rows: List[RosterAssignment] = [
            RosterAssignment(
                roster_run_id=run_row.roster_run_id,
                employee_id=asg.employee_id,
                brand_id=asg.brand_id,
                process_id=asg.process_id,
                work_date=asg.work_date,
                shift_id=asg.shift_id,
                assignment_status=asg.assignment_status,
                assignment_role=(
                    asg.role_label
                    if asg.role_label is not None
                    else ("BACKUP" if asg.is_backup else "PRIMARY")
                ),
                assigned_hours=_to_decimal(asg.assigned_hours, scale=2) or Decimal("0.00"),
                is_manual_override=asg.is_manual_override,
            )
            for asg in mapped.assignments
        ]
        if assignment_rows:
            db.add_all(assignment_rows)

        conflict_rows: List[RosterConflict] = [
            RosterConflict(
                roster_run_id=run_row.roster_run_id,
                conflict_code=c.conflict_code[:MAX_CONFLICT_CODE_LENGTH],
                severity=c.severity,
                brand_id=c.brand_id,
                process_id=c.process_id,
                employee_id=c.employee_id,
                conflict_date=c.conflict_date,
                required_value=_to_decimal(c.required_value, scale=2),
                actual_value=_to_decimal(c.actual_value, scale=2),
                message=c.message,
                resolution_status=c.resolution_status,
            )
            for c in mapped.conflicts
        ]
        if conflict_rows:
            db.add_all(conflict_rows)

        # Persist or carry forward authoritative replacement-off obligations cleanly
        # ONLY for solved OPTIMAL/FEASIBLE runs (failed/infeasible attempts never touch obligations).
        if (
            mapped.has_solution
            and mapped.recommended_run_status in {"OPTIMAL", "FEASIBLE"}
            and mapped.replacement_off_requirements
        ):
            known_holiday_ids = set(db.scalars(select(PublicHoliday.holiday_id)).all())
            new_ob_pairs: List[tuple[Any, RosterReplacementOffObligation]] = []

            for req in mapped.replacement_off_requirements:
                existing_ob: Optional[RosterReplacementOffObligation] = None
                if req.obligation_id is not None:
                    cand_ob = db.get(RosterReplacementOffObligation, req.obligation_id)
                    if (
                        cand_ob is not None
                        and cand_ob.employee_id == req.employee_id
                        and cand_ob.holiday_date == req.holiday_date
                        and cand_ob.status == "PENDING_MANAGER_SELECTION"
                    ):
                        existing_ob = cand_ob

                if existing_ob is None and req.is_carried_over:
                    existing_ob = db.scalars(
                        select(RosterReplacementOffObligation)
                        .filter(
                            RosterReplacementOffObligation.employee_id == req.employee_id,
                            RosterReplacementOffObligation.holiday_date == req.holiday_date,
                            RosterReplacementOffObligation.status == "PENDING_MANAGER_SELECTION",
                            RosterReplacementOffObligation.holiday_date < mapped.start_date,
                        )
                        .order_by(RosterReplacementOffObligation.obligation_id.asc())
                    ).first()

                if existing_ob is not None:
                    # Carry-forward links the SAME single authoritative row to the new active run,
                    # preserving obligation_id and immutable origin_roster_run_id without duplication.
                    existing_ob.roster_run_id = run_row.roster_run_id
                    existing_ob.is_carried_over = True
                    existing_ob.requires_carry_forward_review = req.requires_carry_forward_review
                    req.obligation_id = int(existing_ob.obligation_id)
                else:
                    new_ob = RosterReplacementOffObligation(
                        origin_roster_run_id=run_row.roster_run_id,
                        roster_run_id=run_row.roster_run_id,
                        employee_id=req.employee_id,
                        holiday_date=req.holiday_date,
                        holiday_id=req.holiday_id if req.holiday_id in known_holiday_ids else None,
                        holiday_name=req.holiday_name[:120] if req.holiday_name else None,
                        source_reason=req.reason[:60],
                        status="PENDING_MANAGER_SELECTION",
                        is_carried_over=False,
                        requires_carry_forward_review=req.requires_carry_forward_review,
                    )
                    db.add(new_ob)
                    new_ob_pairs.append((req, new_ob))

            if new_ob_pairs:
                db.flush()
                for req, ob_row in new_ob_pairs:
                    req.obligation_id = int(ob_row.obligation_id)

            run_row.notes = _build_run_notes_json(
                mapped,
                region_code,
                pre_solver_result,
                model_config=model_config,
                prior_context=prior_context,
                solver_engine=solver_engine,
                extra_notes=extra_notes,
            )

        db.commit()
        db.refresh(run_row)
        return run_row
    except Exception:
        db.rollback()
        raise


def persist_pre_solver_failed_run(
    db: Session,
    year: int,
    month: int,
    mode: str,
    region_code: str,
    validation_result: PreSolverValidationResult,
    roster_name: Optional[str] = None,
    created_by_user_id: Optional[int] = None,
    created_by_employee_id: Optional[str] = None,
    known_employee_ids: Optional[set[str]] = None,
    known_brand_ids: Optional[set[str]] = None,
    known_process_ids: Optional[set[str]] = None,
    solver_engine: Optional[str] = None,
) -> RosterRun:
    """Persist a pre-solver blocked generation attempt atomically with status='FAILED'."""
    resolved_name = (
        roster_name.strip()
        if roster_name and roster_name.strip()
        else f"Roster {year}-{month:02d} ({mode})"
    )[:150]

    notes_payload = {
        "region_code": region_code,
        "pre_solver_valid": False,
        "validation_status": "FAILED",
        "independent_validation_completed": False,
        "is_valid": False,
        "is_publishable": False,
        "publishability_reason": "Pre-solver configuration validation failed.",
        "blocking_error_count": len(validation_result.blocking_errors),
        "warning_count": len(validation_result.warnings),
    }
    if solver_engine is not None:
        notes_payload["solver_engine"] = solver_engine

    try:
        run_row = RosterRun(
            roster_name=resolved_name,
            roster_month=date(year, month, 1),
            mode=mode,
            status="FAILED",
            solver_status="PRE_SOLVER_FAILED",
            objective_value=None,
            solver_time_seconds=Decimal("0.000"),
            created_by=created_by_employee_id,
            created_by_user_id=created_by_user_id,
            published_at=None,
            notes=json.dumps(notes_payload, default=_json_default),
        )
        db.add(run_row)
        db.flush()

        conflict_rows: List[RosterConflict] = []
        for issue in validation_result.issues:
            # Nullify invalid/non-existent FK values so conflict recording never fails on bad config references
            emp_fk = (
                issue.employee_id
                if (known_employee_ids is None or issue.employee_id in known_employee_ids)
                else None
            )
            br_fk = (
                issue.brand_id
                if (known_brand_ids is None or issue.brand_id in known_brand_ids)
                else None
            )
            pr_fk = (
                issue.process_id
                if (known_process_ids is None or issue.process_id in known_process_ids)
                else None
            )
            sev = issue.severity if issue.severity in {"INFO", "WARNING", "ERROR", "CRITICAL"} else "ERROR"
            conflict_rows.append(
                RosterConflict(
                    roster_run_id=run_row.roster_run_id,
                    conflict_code=issue.code[:MAX_CONFLICT_CODE_LENGTH],
                    severity=sev,
                    brand_id=br_fk,
                    process_id=pr_fk,
                    employee_id=emp_fk,
                    conflict_date=issue.conflict_date,
                    message=issue.message,
                    resolution_status="OPEN",
                )
            )
        if conflict_rows:
            db.add_all(conflict_rows)

        db.commit()
        db.refresh(run_row)
        return run_row
    except Exception:
        db.rollback()
        raise

