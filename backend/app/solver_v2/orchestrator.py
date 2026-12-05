"""V2 Roster Generation Orchestrator & Persistence Integration (Phase 4).

Executes the complete V2 scheduling pipeline end-to-end:
1. Load V2 inputs (``load_v2_scheduling_data``) + optional published prior-month
   boundary context (never fabricated).
2. Pre-validate inputs (``validate_v2_scheduling_data``); persist ``FAILED`` audit
   run with ``solver_engine = 'v2'`` and raise ``PreSolverValidationError`` on block.
3. Build and solve ONE CP-SAT model in a single ``Solve()`` call (``solve_v2_roster``).
4. Independently validate the result (``validate_v2_roster_solution``).
5. Map to ``MappedRosterResult`` (``map_v2_roster_result``).
6. Reject invalid or non-publishable STRICT solutions prior to persistence
   (never persisting invalid candidate schedules as valid rosters and never
   auto-publishing or auto-creating comp-offs).
7. Persist atomically using ``app.solver.persistence.persist_mapped_roster_run``
   with ``solver_engine = 'v2'`` in ``roster_runs.notes``.
"""

from __future__ import annotations

from datetime import date, timedelta
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.roster import RosterReplacementOffObligation, RosterRun
from app.schemas.roster_schemas import (
    HistoricalContextStatusResponse,
    RosterGenerationRequest,
    RosterGenerationResponse,
    RosterPreferenceOutcomeResponse,
)
from app.solver.boundary_context import load_published_prior_month_context
from app.solver.model_builder import (
    PendingReplacementOffObligation,
    PreSolverValidationError,
    PriorMonthEmployeeContext,
)
from app.solver.persistence import persist_mapped_roster_run, persist_pre_solver_failed_run
from app.solver.result_mapper import MappedRosterResult
from app.solver_v2.cp_solver import V2SolverConfig, solve_v2_roster
from app.solver_v2.data_loader import load_v2_scheduling_data
from app.solver_v2.mapper import map_v2_roster_result
from app.solver_v2.pre_validator import PreSolverValidationResult, validate_v2_scheduling_data
from app.solver_v2.validator import validate_v2_roster_solution


class V2InvalidRosterPersistenceError(ValueError):
    """Raised when attempting to persist an invalid or non-publishable STRICT roster."""


def _convert_prior_month_context(
    request: RosterGenerationRequest,
) -> Optional[Dict[str, PriorMonthEmployeeContext]]:
    if not request.prior_month_context:
        return None
    converted: Dict[str, PriorMonthEmployeeContext] = {}
    for emp_id, ctx in request.prior_month_context.items():
        if ctx.employee_id != emp_id:
            raise ValueError(
                f"prior_month_context key '{emp_id}' does not match employee_id '{ctx.employee_id}'."
            )
        converted[emp_id] = PriorMonthEmployeeContext(
            employee_id=ctx.employee_id,
            carry_forward_sevenths=ctx.carry_forward_sevenths,
            boundary_week_prior_days=ctx.boundary_week_prior_days,
            boundary_week_prior_accrual_sevenths=ctx.boundary_week_prior_accrual_sevenths,
            boundary_week_actual_offs=ctx.boundary_week_actual_offs,
            boundary_week_actual_work_minutes=ctx.boundary_week_actual_work_minutes,
            boundary_week_prior_weekly_cap_minutes=ctx.boundary_week_prior_weekly_cap_minutes,
            has_published_history=ctx.has_published_history,
            carried_pending_replacement_offs=[
                PendingReplacementOffObligation(
                    employee_id=ob.employee_id,
                    holiday_date=ob.holiday_date,
                    holiday_id=ob.holiday_id,
                    holiday_name=ob.holiday_name,
                    status=ob.status,
                    auto_approved_comp_off=False,
                    reason=ob.reason,
                )
                for ob in ctx.carried_pending_replacement_offs
            ],
        )
    return converted


def _load_carried_pending_obligations(
    db: Session,
    *,
    year: int,
    month: int,
    region_code: str,
    active_employee_ids: Set[str],
    prior_context: Optional[Dict[str, PriorMonthEmployeeContext]],
) -> Optional[Dict[str, PriorMonthEmployeeContext]]:
    month_start = date(year, month, 1)
    rows = list(
        db.scalars(
            select(RosterReplacementOffObligation)
            .join(RosterRun, RosterReplacementOffObligation.roster_run_id == RosterRun.roster_run_id)
            .options(joinedload(RosterReplacementOffObligation.roster_run))
            .filter(
                RosterReplacementOffObligation.status == "PENDING_MANAGER_SELECTION",
                RosterReplacementOffObligation.holiday_date < month_start,
                RosterRun.status.in_(("OPTIMAL", "FEASIBLE", "PUBLISHED")),
            )
            .order_by(RosterReplacementOffObligation.holiday_date.asc(), RosterReplacementOffObligation.obligation_id.asc())
        ).all()
    )
    if not rows:
        return prior_context

    merged: Dict[str, PriorMonthEmployeeContext] = dict(prior_context) if prior_context else {}
    seen: Set[Tuple[str, date]] = set()
    for emp_id, ctx in merged.items():
        for ob in ctx.carried_pending_replacement_offs:
            seen.add((emp_id, ob.holiday_date))

    for row in rows:
        if row.employee_id not in active_employee_ids:
            continue
        run_region = "IN-MH"
        if row.roster_run is not None and row.roster_run.notes:
            try:
                parsed = json.loads(row.roster_run.notes)
                if isinstance(parsed, dict) and parsed.get("region_code"):
                    run_region = str(parsed["region_code"])
            except Exception:
                pass
        if run_region != region_code:
            continue
        key = (row.employee_id, row.holiday_date)
        if key in seen:
            continue
        ctx = merged.setdefault(row.employee_id, PriorMonthEmployeeContext(employee_id=row.employee_id))
        ctx.carried_pending_replacement_offs.append(
            PendingReplacementOffObligation(
                employee_id=row.employee_id,
                holiday_date=row.holiday_date,
                holiday_id=row.holiday_id,
                holiday_name=row.holiday_name,
                status=row.status,
                auto_approved_comp_off=False,
                reason=row.source_reason,
                obligation_id=int(row.obligation_id),
                selected_replacement_date=row.selected_replacement_date,
            )
        )
        seen.add(key)

    return merged if merged else None


def validate_v2_persistable(
    mapped: MappedRosterResult,
    *,
    allow_infeasible_audit: bool = False,
    allow_unpublishable_missing_history: bool = False,
) -> None:
    """Enforce persistence safety gates before touching PostgreSQL.

    - Never allow automatic publishing (recommended_run_status must not be PUBLISHED).
    - Reject any OPTIMAL/FEASIBLE candidate unless independent validation succeeded.
    - Reject any invalid or unvalidated STRICT result (allowing valid STRICT
      generation under missing/partial prior-month history when ``allow_unpublishable_missing_history=True``
      so generation stays available while publishing remains blocked).
    """
    if mapped.recommended_run_status == "PUBLISHED":
        raise V2InvalidRosterPersistenceError("V2 persistence never allows auto-publishing rosters.")

    if mapped.has_solution and not mapped.independent_validation_completed:
        raise V2InvalidRosterPersistenceError(
            "Refusing to persist V2 roster without completed independent validation."
        )

    if mapped.recommended_run_status in {"OPTIMAL", "FEASIBLE"} and not mapped.is_valid:
        raise V2InvalidRosterPersistenceError(
            f"Refusing to persist invalid roster under status '{mapped.recommended_run_status}'."
        )

    if mapped.mode == "STRICT":
        is_conflict_only_infeasible = (
            allow_infeasible_audit
            and mapped.recommended_run_status == "INFEASIBLE"
            and not mapped.has_solution
            and not mapped.day_schedules
            and not mapped.assignments
        )
        is_valid_unpublishable_history = (
            allow_unpublishable_missing_history
            and mapped.is_valid
            and mapped.independent_validation_completed
            and mapped.recommended_run_status in {"OPTIMAL", "FEASIBLE"}
        )
        if not is_conflict_only_infeasible and not is_valid_unpublishable_history:
            if not mapped.is_valid or not mapped.is_publishable:
                raise V2InvalidRosterPersistenceError(
                    "Refusing to persist invalid or non-publishable STRICT V2 roster "
                    f"(status={mapped.recommended_run_status}, is_valid={mapped.is_valid}, "
                    f"is_publishable={mapped.is_publishable})."
                )


def persist_v2_mapped_roster_run(
    db: Session,
    mapped: MappedRosterResult,
    *,
    region_code: str = "IN-MH",
    roster_name: Optional[str] = None,
    created_by_user_id: Optional[int] = None,
    created_by_employee_id: Optional[str] = None,
    pre_solver_result: Optional[PreSolverValidationResult] = None,
    solver_config: Optional[V2SolverConfig] = None,
    prior_context: Optional[Dict[str, PriorMonthEmployeeContext]] = None,
    extra_notes: Optional[Dict[str, Any]] = None,
    allow_infeasible_audit: bool = False,
    allow_unpublishable_missing_history: bool = False,
) -> RosterRun:
    """Validate persistence safety gates, then persist atomically with solver_engine='v2'."""
    hist_meta = (
        extra_notes.get("historical_context_status")
        if isinstance(extra_notes, dict) and isinstance(extra_notes.get("historical_context_status"), dict)
        else {}
    )
    inferred_missing_hist = hist_meta.get("historical_status") in {"COLD_START_MISSING", "PARTIAL_MISSING"}
    validate_v2_persistable(
        mapped,
        allow_infeasible_audit=allow_infeasible_audit,
        allow_unpublishable_missing_history=allow_unpublishable_missing_history or inferred_missing_hist,
    )
    return persist_mapped_roster_run(
        db=db,
        mapped=mapped,
        region_code=region_code,
        roster_name=roster_name,
        created_by_user_id=created_by_user_id,
        created_by_employee_id=created_by_employee_id,
        pre_solver_result=pre_solver_result,  # type: ignore[arg-type]
        model_config=solver_config,
        prior_context=prior_context,
        solver_engine="v2",
        extra_notes=extra_notes,
    )


def generate_v2_roster_workflow(
    db: Session,
    request: RosterGenerationRequest,
    created_by_user_id: Optional[int] = None,
    created_by_employee_id: Optional[str] = None,
    *,
    persist_infeasible_audit: bool = True,
) -> RosterGenerationResponse:
    """Execute V2 data loading -> pre-validation -> CP-SAT -> independent validation -> mapping -> persistence."""
    solver_config = V2SolverConfig(
        mode=request.mode,
        allow_multi_brand_per_shift=request.allow_multi_brand_per_shift,
        max_brands_per_employee_per_day=request.max_brands_per_employee_per_day,
        holiday_on_fixed_off_policy=request.holiday_on_fixed_off_policy,
        max_time_in_seconds=request.max_time_in_seconds,
        num_workers=request.num_workers,
        random_seed=request.random_seed,
        relative_gap_limit=request.relative_gap_limit,
    )
    solver_config.validate()

    prior_context = _convert_prior_month_context(request)
    scheduling_data = load_v2_scheduling_data(
        session=db,
        year=request.year,
        month=request.month,
        region_code=request.region_code,
    )
    prior_context = load_published_prior_month_context(
        db=db,
        year=request.year,
        month=request.month,
        region_code=request.region_code,
        active_employee_ids=set(scheduling_data.employees.keys()),
        explicit_prior_context=prior_context,
    )
    prior_context = _load_carried_pending_obligations(
        db=db,
        year=request.year,
        month=request.month,
        region_code=request.region_code,
        active_employee_ids=set(scheduling_data.employees.keys()),
        prior_context=prior_context,
    )

    pre_solver_result = validate_v2_scheduling_data(scheduling_data)
    if not pre_solver_result.is_valid:
        failed_run = persist_pre_solver_failed_run(
            db=db,
            year=request.year,
            month=request.month,
            mode=request.mode,
            region_code=request.region_code,
            validation_result=pre_solver_result,  # type: ignore[arg-type]
            roster_name=request.roster_name,
            created_by_user_id=created_by_user_id,
            created_by_employee_id=created_by_employee_id,
            known_employee_ids=set(scheduling_data.employees.keys()),
            known_brand_ids=set(scheduling_data.brands.keys()),
            known_process_ids=set(scheduling_data.processes.keys()),
            solver_engine="v2",
        )
        err = PreSolverValidationError(pre_solver_result)  # type: ignore[arg-type]
        setattr(err, "roster_run_id", int(failed_run.roster_run_id))
        raise err

    solve_result = solve_v2_roster(
        data=scheduling_data,
        config=solver_config,
        prior_month_context=prior_context,
    )
    validation_result = validate_v2_roster_solution(
        data=scheduling_data,
        solve_result=solve_result,
        config=solver_config,
        prior_month_context=prior_context,
        employee_qualifications=scheduling_data.employee_qualifications,
    )

    mapped, extra_notes = map_v2_roster_result(
        data=scheduling_data,
        solve_result=solve_result,
        validation_result=validation_result,
        pre_solver_result=pre_solver_result,
        prior_month_context=prior_context,
    )

    persisted_run = persist_v2_mapped_roster_run(
        db=db,
        mapped=mapped,
        region_code=request.region_code,
        roster_name=request.roster_name,
        created_by_user_id=created_by_user_id,
        created_by_employee_id=created_by_employee_id,
        pre_solver_result=pre_solver_result,
        solver_config=solver_config,
        prior_context=prior_context,
        extra_notes=extra_notes,
        allow_infeasible_audit=persist_infeasible_audit,
        allow_unpublishable_missing_history=(
            validation_result.historical_status in {"COLD_START_MISSING", "PARTIAL_MISSING"}
        ),
    )

    reason_lookup: Dict[Tuple[str, Optional[date]], str] = {}
    for item in extra_notes.get("v2_preference_outcomes", []):
        if isinstance(item, dict):
            pid = str(item.get("preference_id", ""))
            for d_iso, rsn in (item.get("unsatisfied_reasons") or {}).items():
                reason_lookup[(pid, date.fromisoformat(d_iso))] = str(rsn)

    pref_responses: List[RosterPreferenceOutcomeResponse] = [
        RosterPreferenceOutcomeResponse(
            preference_id=po.preference_id,
            employee_id=po.employee_id,
            preference_type=po.preference_type,
            target_date=po.target_date,
            weekday=po.weekday,
            preferred_shift_id=po.preferred_shift_id,
            weight=po.weight,
            satisfied=po.satisfied,
            actual_status=po.actual_status,
            actual_shift_id=po.actual_shift_id,
            message=po.message,
            unsatisfied_reason=(
                reason_lookup.get((po.preference_id, po.target_date)) if not po.satisfied else None
            ),
        )
        for po in mapped.preference_outcomes
    ]
    hist_status_raw = extra_notes.get("historical_context_status")
    hist_status_resp = (
        HistoricalContextStatusResponse.model_validate(hist_status_raw)
        if isinstance(hist_status_raw, dict)
        else None
    )

    return RosterGenerationResponse(
        roster_run_id=int(persisted_run.roster_run_id),
        roster_name=persisted_run.roster_name,
        solver_engine="v2",
        persisted=True,
        created_at=persisted_run.created_at,
        published_at=persisted_run.published_at,
        year=mapped.year,
        month=mapped.month,
        start_date=mapped.start_date,
        end_date=mapped.end_date,
        mode=mapped.mode,
        region_code=request.region_code,
        recommended_run_status=mapped.recommended_run_status,
        is_valid=mapped.is_valid,
        is_publishable=mapped.is_publishable,
        publishability_reason=mapped.publishability_reason,
        pre_solver_valid=pre_solver_result.is_valid,
        pre_solver_blocking_errors=pre_solver_result.blocking_errors,
        pre_solver_warnings=pre_solver_result.warnings,
        solver_status=mapped.solver_status,
        has_solution=mapped.has_solution,
        solver_feasible=mapped.solver_feasible,
        solver_optimal=mapped.solver_optimal,
        objective_value=mapped.objective_value,
        runtime_seconds=mapped.runtime_seconds,
        stage_results=mapped.stage_results,
        solver_statistics=mapped.solver_statistics,
        validation_status=mapped.validation_status,
        independent_validation_completed=mapped.independent_validation_completed,
        validation_error_count=mapped.validation_error_count,
        validation_warning_count=mapped.validation_warning_count,
        validation_info_count=mapped.validation_info_count,
        day_schedules=mapped.day_schedules,
        assignments=mapped.assignments,
        coverage_results=mapped.coverage_results,
        employee_workloads=mapped.employee_workloads,
        weekly_off_ledgers=mapped.weekly_off_ledgers,
        replacement_off_requirements=mapped.replacement_off_requirements,
        conflicts=mapped.conflicts,
        hard_constraint_errors=mapped.hard_constraint_errors,
        diagnostic_shortages=mapped.diagnostic_shortages,
        warnings=mapped.warnings,
        preference_conflicts=mapped.preference_conflicts,
        preference_outcomes=pref_responses,
        historical_context_status=hist_status_resp,
        summary=mapped.summary,
    )
