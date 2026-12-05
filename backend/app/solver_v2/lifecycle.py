"""V2 Lifecycle Integration Helpers for Overrides, Replacement Offs, and Publishing (Phase 5).

Keeps manual edits, replacement weekly-off resolution, and pre-publish live
validation compatible with V2 rosters (``solver_engine == "v2"``) without altering
V1 validation or persistence contracts.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roster import RosterAssignment, RosterDaySchedule, RosterRun
from app.solver.lexicographic_solver import ExtractedCoverageShortage
from app.solver.model_builder import PriorMonthEmployeeContext
from app.solver.result_mapper import MappedRosterResult
from app.solver_v2.cp_solver import (
    ExtractedDaySchedule as V2ExtractedDaySchedule,
    ExtractedProcessAssignment as V2ExtractedProcessAssignment,
    ProposedReplacementOffRequirement as V2ProposedReplacementOffRequirement,
    V2SolveResult,
    V2SolverConfig,
    _evaluate_preferences,
)
from app.solver_v2.data_loader import V2SchedulingInputData, load_v2_scheduling_data
from app.solver_v2.mapper import map_v2_roster_result
from app.solver_v2.validator import V2ValidationResult, validate_v2_roster_solution


def reconstruct_v2_solver_config(mode: str, notes: Dict[str, Any]) -> V2SolverConfig:
    """Reconstruct V2SolverConfig safely from persisted run notes."""
    raw_cfg = notes.get("model_config")
    if isinstance(raw_cfg, dict):
        try:
            cfg = V2SolverConfig(
                mode=mode,
                allow_multi_brand_per_shift=bool(raw_cfg.get("allow_multi_brand_per_shift", True)),
                max_brands_per_employee_per_day=raw_cfg.get("max_brands_per_employee_per_day"),
                holiday_on_fixed_off_policy=str(
                    raw_cfg.get("holiday_on_fixed_off_policy", "COMPENSATORY_ROLLOVER")
                ),
            )
            cfg.validate()
            return cfg
        except Exception:
            pass
    return V2SolverConfig(mode=mode)


def _build_v2_solve_result(
    *,
    data: V2SchedulingInputData,
    mode: str,
    notes: Dict[str, Any],
    solver_status: str,
    objective_value: Optional[float],
    runtime_seconds: float,
    extracted_schedules: Sequence[Any],
    extracted_assignments: Sequence[Any],
    coverage_shortages: Sequence[ExtractedCoverageShortage],
    replacement_off_requirements: Sequence[Any],
) -> V2SolveResult:
    """Convert canonical schedules/assignments/obligations into a V2SolveResult."""
    v2_scheds: List[V2ExtractedDaySchedule] = []
    day_status_map: Dict[Tuple[str, date], str] = {}
    for ds in extracted_schedules:
        v2_ds = V2ExtractedDaySchedule(
            employee_id=ds.employee_id,
            work_date=ds.work_date,
            status=ds.status,
            shift_id=ds.shift_id,
            assigned_hours=float(ds.assigned_hours),
            assigned_minutes=int(ds.assigned_minutes),
            shift_net_hours=float(ds.shift_net_hours),
            shift_net_minutes=int(ds.shift_net_minutes),
            buffer_hours=float(ds.buffer_hours),
            buffer_minutes=int(ds.buffer_minutes),
            absence_source_id=getattr(ds, "absence_source_id", None),
        )
        v2_scheds.append(v2_ds)
        day_status_map[(ds.employee_id, ds.work_date)] = ds.status

    v2_asgs: List[V2ExtractedProcessAssignment] = []
    alloc_by_ed: Dict[Tuple[str, date], List[Tuple[str, str]]] = {}
    for a in extracted_assignments:
        role_val = getattr(a, "assignment_role", None) or (
            "BACKUP" if getattr(a, "is_backup", False) else "PRIMARY"
        )
        v2_asgs.append(
            V2ExtractedProcessAssignment(
                employee_id=a.employee_id,
                work_date=a.work_date,
                brand_id=a.brand_id,
                process_id=a.process_id,
                shift_id=a.shift_id or "",
                assignment_status=getattr(a, "assignment_status", "WORK"),
                assigned_hours=float(a.assigned_hours),
                assigned_minutes=int(a.assigned_minutes),
                is_backup=(role_val == "BACKUP"),
                assignment_role=role_val,
            )
        )
        alloc_by_ed.setdefault((a.employee_id, a.work_date), []).append((a.brand_id, a.process_id))

    v2_reps: List[V2ProposedReplacementOffRequirement] = [
        V2ProposedReplacementOffRequirement(
            employee_id=r.employee_id,
            holiday_date=r.holiday_date,
            holiday_id=r.holiday_id,
            holiday_name=r.holiday_name,
            status=r.status,
            auto_approved_comp_off=bool(getattr(r, "auto_approved_comp_off", False)),
            is_carried_over=bool(getattr(r, "is_carried_over", False)),
            eligible_candidate_dates=list(getattr(r, "eligible_candidate_dates", []) or []),
            requires_carry_forward_review=bool(getattr(r, "requires_carry_forward_review", False)),
            reason=str(getattr(r, "reason", "PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF")),
            obligation_id=getattr(r, "obligation_id", None),
            selected_replacement_date=getattr(r, "selected_replacement_date", None),
        )
        for r in replacement_off_requirements
    ]

    pref_outcomes = _evaluate_preferences(data, day_status_map, alloc_by_ed)
    preserved_calls = int(notes.get("solve_calls", 1) or 1)
    return V2SolveResult(
        mode=mode,
        status=solver_status,
        has_solution=True,
        solver_feasible=bool(notes.get("solver_feasible", True)),
        solver_optimal=bool(notes.get("solver_optimal", solver_status == "OPTIMAL")),
        is_publishable=False,
        objective_value=objective_value,
        best_objective_bound=objective_value,
        runtime_seconds=runtime_seconds,
        wall_time_seconds=runtime_seconds,
        solve_calls=preserved_calls,
        day_schedules=v2_scheds,
        assignments=v2_asgs,
        coverage_shortages=[],
        replacement_off_requirements=v2_reps,
        preference_outcomes=pref_outcomes,
    )


def validate_v2_candidate(
    *,
    data: V2SchedulingInputData,
    mode: str,
    notes: Dict[str, Any],
    solver_status: str,
    objective_value: Optional[float],
    runtime_seconds: float,
    extracted_schedules: Sequence[Any],
    extracted_assignments: Sequence[Any],
    coverage_shortages: Sequence[ExtractedCoverageShortage],
    replacement_off_requirements: Sequence[Any],
    prior_context: Dict[str, PriorMonthEmployeeContext],
) -> Tuple[V2ValidationResult, V2SolveResult]:
    """Run independent V2 validation on an in-memory candidate roster."""
    cfg = reconstruct_v2_solver_config(mode, notes)
    v2_solve_res = _build_v2_solve_result(
        data=data,
        mode=mode,
        notes=notes,
        solver_status=solver_status,
        objective_value=objective_value,
        runtime_seconds=runtime_seconds,
        extracted_schedules=extracted_schedules,
        extracted_assignments=extracted_assignments,
        coverage_shortages=coverage_shortages,
        replacement_off_requirements=replacement_off_requirements,
    )
    validation_result = validate_v2_roster_solution(
        data=data,
        solve_result=v2_solve_res,
        config=cfg,
        prior_month_context=prior_context,
        employee_qualifications=data.employee_qualifications,
    )
    return validation_result, v2_solve_res


def map_v2_candidate_result(
    *,
    data: V2SchedulingInputData,
    solve_result: V2SolveResult,
    validation_result: V2ValidationResult,
    prior_context: Dict[str, PriorMonthEmployeeContext],
    coverage_shortages: Sequence[ExtractedCoverageShortage],
    notes: Dict[str, Any],
) -> Tuple[MappedRosterResult, Dict[str, Any]]:
    """Map validated V2 candidate roster + preserve non-overwritten V2 notes metadata."""
    # Ensure diagnostic coverage shortages are mapped cleanly when DIAGNOSTIC mode edits occur
    if solve_result.mode == "DIAGNOSTIC" and coverage_shortages:
        from app.solver_v2.cp_solver import ExtractedCoverageShortage as V2Shortage

        solve_result.coverage_shortages = [
            V2Shortage(
                brand_id=s.brand_id,
                process_id=s.process_id,
                work_date=s.work_date,
                required_min_staff=s.required_min_staff,
                assigned_staff=s.assigned_staff,
                shortage_headcount=s.shortage_headcount,
                conflict_code=s.conflict_code,
                severity=s.severity,
            )
            for s in coverage_shortages
        ]

    mapped, extra_notes = map_v2_roster_result(
        data=data,
        solve_result=solve_result,
        validation_result=validation_result,
        pre_solver_result=None,
        prior_month_context=prior_context,
    )
    extra_notes["solver_engine"] = "v2"
    extra_notes["solve_calls"] = int(notes.get("solve_calls", solve_result.solve_calls) or 1)
    return mapped, extra_notes


def verify_v2_live_validation_for_publish(
    db: Session,
    *,
    run: RosterRun,
    notes: Dict[str, Any],
    reconstruct_prior_context_fn: Any,
) -> Tuple[str, bool, bool, List[str], Dict[str, Any]]:
    """Independently re-validate a persisted V2 run directly before publishing."""
    region_code = str(notes.get("region_code") or "IN-MH")
    year = run.roster_month.year
    month = run.roster_month.month

    data = load_v2_scheduling_data(
        session=db, year=year, month=month, region_code=region_code
    )
    prior_context, saved_replacements = reconstruct_prior_context_fn(
        db=db,
        roster_run_id=int(run.roster_run_id),
        run_start_date=data.start_date,
        notes=notes,
    )

    sched_rows = list(
        db.scalars(
            select(RosterDaySchedule)
            .filter(RosterDaySchedule.roster_run_id == run.roster_run_id)
            .order_by(RosterDaySchedule.employee_id, RosterDaySchedule.work_date)
        ).all()
    )
    asg_rows = list(
        db.scalars(
            select(RosterAssignment)
            .filter(RosterAssignment.roster_run_id == run.roster_run_id)
            .order_by(
                RosterAssignment.work_date,
                RosterAssignment.employee_id,
                RosterAssignment.brand_id,
                RosterAssignment.process_id,
            )
        ).all()
    )

    extracted_schedules: List[V2ExtractedDaySchedule] = []
    day_status_map: Dict[Tuple[str, date], str] = {}
    for row in sched_rows:
        eff_mins = int(round(float(row.assigned_hours or 0.0) * 60))
        sh = data.shifts.get(row.shift_id) if (row.status == "WORK" and row.shift_id) else None
        net_mins = sh.net_work_minutes if sh else 0
        net_hours = sh.net_work_hours if sh else 0.0
        buf_mins = max(0, net_mins - eff_mins) if (row.status == "WORK" and sh) else 0
        buf_hours = round(buf_mins / 60.0, 2) if (row.status == "WORK" and sh) else 0.0
        abs_rec = data.get_absence(row.employee_id, row.work_date)
        extracted_schedules.append(
            V2ExtractedDaySchedule(
                employee_id=row.employee_id,
                work_date=row.work_date,
                status=row.status,
                shift_id=row.shift_id,
                assigned_hours=round(eff_mins / 60.0, 2),
                assigned_minutes=eff_mins,
                shift_net_hours=net_hours,
                shift_net_minutes=net_mins,
                buffer_hours=buf_hours,
                buffer_minutes=buf_mins,
                absence_source_id=abs_rec.source_id if abs_rec else None,
            )
        )
        day_status_map[(row.employee_id, row.work_date)] = row.status

    extracted_assignments: List[V2ExtractedProcessAssignment] = []
    alloc_by_ed: Dict[Tuple[str, date], List[Tuple[str, str]]] = {}
    for a in asg_rows:
        mins = int(round(float(a.assigned_hours or 0.0) * 60))
        role_val = a.assignment_role or data.get_assignment_type(
            a.employee_id, a.work_date, a.brand_id, a.process_id
        )
        extracted_assignments.append(
            V2ExtractedProcessAssignment(
                employee_id=a.employee_id,
                work_date=a.work_date,
                brand_id=a.brand_id,
                process_id=a.process_id,
                shift_id=a.shift_id or "",
                assignment_status=a.assignment_status,
                assigned_hours=round(mins / 60.0, 2),
                assigned_minutes=mins,
                is_backup=(role_val == "BACKUP"),
                assignment_role=role_val,
            )
        )
        alloc_by_ed.setdefault((a.employee_id, a.work_date), []).append((a.brand_id, a.process_id))

    val_res, v2_solve_res = validate_v2_candidate(
        data=data,
        mode=run.mode,
        notes=notes,
        solver_status=run.solver_status or run.status,
        objective_value=float(run.objective_value) if run.objective_value is not None else None,
        runtime_seconds=float(run.solver_time_seconds or 0.0),
        extracted_schedules=extracted_schedules,
        extracted_assignments=extracted_assignments,
        coverage_shortages=[],
        replacement_off_requirements=saved_replacements,
        prior_context=prior_context,
    )
    from app.solver_v2.mapper import _build_historical_context_status

    hist_status_dict = _build_historical_context_status(data, val_res, prior_context)
    err_msgs = [f"[{i.code}] {i.message}" for i in val_res.blocking_errors]
    return val_res.validation_status, val_res.is_valid, val_res.is_publishable, err_msgs, hist_status_dict
