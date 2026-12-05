"""End-to-End Roster Generation Workflow Orchestrator (Module 3 Step 8).

Connects existing Steps 2-7 in sequence without duplicating scheduling math
or persisting generated roster records to PostgreSQL (reserved for Step 9):
1. Data Loader (`load_scheduling_data`) + active `employee_qualifications` lookup
2. Pre-Solver Validator (`validate_scheduling_data`)
3. CP-SAT Model Builder (`build_roster_model`)
4. Lexicographic CP-SAT Solver (`solve_roster_model`)
5. Independent Roster Validator (`validate_roster_solution`)
6. Result & Conflict Mapper (`map_roster_result`)
"""

from datetime import date
import json
from typing import Dict, Optional, Set, Tuple
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.master import EmployeeQualification
from app.models.roster import RosterReplacementOffObligation, RosterRun
from app.schemas.roster_schemas import (
    RosterGenerationRequest,
    RosterGenerationResponse,
    RosterPreferenceOutcomeResponse,
    ValidationIssueResponse,
)
from app.solver.boundary_context import load_published_prior_month_context
from app.solver.data_loader import load_scheduling_data
from app.solver.independent_validator import validate_roster_solution
from app.solver.lexicographic_solver import SolverExecutionConfig, solve_roster_model
from app.solver.model_builder import (
    ModelConfig,
    PendingReplacementOffObligation,
    PreSolverValidationError,
    PriorMonthEmployeeContext,
    build_roster_model,
)
from app.solver.persistence import (
    persist_mapped_roster_run,
    persist_pre_solver_failed_run,
)
from app.solver.pre_solver_validator import validate_scheduling_data
from app.solver.result_mapper import MappedRosterResult, map_roster_result


def _load_active_employee_qualifications(session: Session) -> Dict[str, Set[str]]:
    """Load active process qualifications grouped by employee_id (read-only)."""
    rows = session.execute(
        select(EmployeeQualification.employee_id, EmployeeQualification.process_id).filter(
            EmployeeQualification.is_active == True
        )
    ).all()
    quals: Dict[str, Set[str]] = {}
    for emp_id, process_id in rows:
        quals.setdefault(emp_id, set()).add(process_id)
    return quals


def _convert_prior_month_context(
    request: RosterGenerationRequest,
) -> Optional[Dict[str, PriorMonthEmployeeContext]]:
    """Convert API prior_month_context payload into Step 4 PriorMonthEmployeeContext objects."""
    if not request.prior_month_context:
        return None
    converted: Dict[str, PriorMonthEmployeeContext] = {}
    for emp_id, ctx in request.prior_month_context.items():
        if ctx.employee_id != emp_id:
            raise ValueError(
                f"prior_month_context key '{emp_id}' does not match employee_id '{ctx.employee_id}'."
            )
        obligations = [
            PendingReplacementOffObligation(
                employee_id=ob.employee_id,
                holiday_date=ob.holiday_date,
                holiday_id=ob.holiday_id,
                holiday_name=ob.holiday_name,
                status=ob.status,
                auto_approved_comp_off=ob.auto_approved_comp_off,
                reason=ob.reason,
            )
            for ob in ctx.carried_pending_replacement_offs
        ]
        converted[emp_id] = PriorMonthEmployeeContext(
            employee_id=ctx.employee_id,
            carry_forward_sevenths=ctx.carry_forward_sevenths,
            boundary_week_prior_days=ctx.boundary_week_prior_days,
            boundary_week_prior_accrual_sevenths=ctx.boundary_week_prior_accrual_sevenths,
            boundary_week_actual_offs=ctx.boundary_week_actual_offs,
            boundary_week_actual_work_minutes=ctx.boundary_week_actual_work_minutes,
            boundary_week_prior_weekly_cap_minutes=ctx.boundary_week_prior_weekly_cap_minutes,
            has_published_history=ctx.has_published_history,
            carried_pending_replacement_offs=obligations,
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
    """Auto-load unresolved prior-month replacement-off obligations from PostgreSQL without duplication."""
    period_start = date(year, month, 1)
    rows = db.scalars(
        select(RosterReplacementOffObligation)
        .join(RosterRun, RosterReplacementOffObligation.roster_run_id == RosterRun.roster_run_id)
        .options(joinedload(RosterReplacementOffObligation.roster_run))
        .filter(
            RosterReplacementOffObligation.status == "PENDING_MANAGER_SELECTION",
            RosterReplacementOffObligation.holiday_date < period_start,
            RosterRun.status.in_(("OPTIMAL", "FEASIBLE", "PUBLISHED")),
        )
        .order_by(RosterReplacementOffObligation.holiday_date.asc(), RosterReplacementOffObligation.obligation_id.asc())
    ).all()

    if not rows:
        return prior_context

    merged: Dict[str, PriorMonthEmployeeContext] = dict(prior_context) if prior_context else {}
    seen_pairs: Dict[Tuple[str, date], PendingReplacementOffObligation] = {}
    for emp_id, ctx in merged.items():
        for ob in ctx.carried_pending_replacement_offs:
            seen_pairs[(emp_id, ob.holiday_date)] = ob

    for ob_row in rows:
        if ob_row.employee_id not in active_employee_ids:
            continue
        run_region = "IN-MH"
        if ob_row.roster_run is not None and ob_row.roster_run.notes:
            try:
                parsed = json.loads(ob_row.roster_run.notes)
                if isinstance(parsed, dict) and parsed.get("region_code"):
                    run_region = str(parsed["region_code"])
            except Exception:
                pass
        if run_region != region_code:
            continue

        key = (ob_row.employee_id, ob_row.holiday_date)
        if key in seen_pairs:
            if seen_pairs[key].obligation_id is None:
                seen_pairs[key].obligation_id = int(ob_row.obligation_id)
            continue

        ctx = merged.get(ob_row.employee_id)
        if ctx is None:
            ctx = PriorMonthEmployeeContext(employee_id=ob_row.employee_id)
            merged[ob_row.employee_id] = ctx

        pending_ob = PendingReplacementOffObligation(
            employee_id=ob_row.employee_id,
            holiday_date=ob_row.holiday_date,
            holiday_id=ob_row.holiday_id,
            holiday_name=ob_row.holiday_name,
            status=ob_row.status,
            auto_approved_comp_off=False,
            reason=ob_row.source_reason,
            obligation_id=int(ob_row.obligation_id),
            selected_replacement_date=ob_row.selected_replacement_date,
        )
        ctx.carried_pending_replacement_offs.append(pending_ob)
        seen_pairs[key] = pending_ob

    return merged if merged else None


def generate_roster_workflow(
    db: Session,
    request: RosterGenerationRequest,
    created_by_user_id: Optional[int] = None,
    created_by_employee_id: Optional[str] = None,
) -> RosterGenerationResponse:
    """Execute Steps 2-7 in sequence and persist the roster run atomically in PostgreSQL."""
    model_config = ModelConfig(
        mode=request.mode,
        allow_multi_brand_per_shift=request.allow_multi_brand_per_shift,
        max_brands_per_employee_per_day=request.max_brands_per_employee_per_day,
        weekly_off_quota_mode=request.weekly_off_quota_mode,
        capacity_counts_full_shift_hours=request.capacity_counts_full_shift_hours,
        trailing_partial_week_policy=request.trailing_partial_week_policy,
        holiday_on_fixed_off_policy=request.holiday_on_fixed_off_policy,
    )
    model_config.validate()

    exec_config = SolverExecutionConfig(
        max_time_in_seconds=request.max_time_in_seconds,
        stage_time_limits=dict(request.stage_time_limits),
        num_workers=request.num_workers,
        random_seed=request.random_seed,
        relative_gap_limit=request.relative_gap_limit,
        enable_lexicographic_optimization=request.enable_lexicographic_optimization,
        max_stage=request.max_stage,
    )
    exec_config.validate()

    prior_context = _convert_prior_month_context(request)

    # Step 2: Load PostgreSQL scheduling inputs (read-only)
    scheduling_data = load_scheduling_data(
        session=db,
        year=request.year,
        month=request.month,
        region_code=request.region_code,
    )
    employee_qualifications = _load_active_employee_qualifications(db)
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

    # Step 3: Pre-Solver Configuration Validation
    pre_solver_result = validate_scheduling_data(scheduling_data)
    if not pre_solver_result.is_valid:
        failed_run = persist_pre_solver_failed_run(
            db=db,
            year=request.year,
            month=request.month,
            mode=request.mode,
            region_code=request.region_code,
            validation_result=pre_solver_result,
            roster_name=request.roster_name,
            created_by_user_id=created_by_user_id,
            created_by_employee_id=created_by_employee_id,
            known_employee_ids=set(scheduling_data.employees.keys()),
            known_brand_ids=set(scheduling_data.brands.keys()),
            known_process_ids=set(scheduling_data.processes.keys()),
            solver_engine="v1",
        )
        err = PreSolverValidationError(pre_solver_result)
        setattr(err, "roster_run_id", int(failed_run.roster_run_id))
        raise err

    # Step 4: CP-SAT Model Builder
    built_model = build_roster_model(
        data=scheduling_data,
        config=model_config,
        validation_result=pre_solver_result,
        prior_month_context=prior_context,
    )

    # Step 5: Solver Execution & Lexicographic Optimization
    solve_result = solve_roster_model(built=built_model, execution_config=exec_config)

    # Step 6: Independent Roster Validation
    validation_result = validate_roster_solution(
        data=scheduling_data,
        solve_result=solve_result,
        model_config=model_config,
        prior_month_context=prior_context,
        employee_qualifications=employee_qualifications,
    )

    # Step 7: Conflict & Result Mapping
    mapped: MappedRosterResult = map_roster_result(
        data=scheduling_data,
        solve_result=solve_result,
        validation_result=validation_result,
        pre_solver_result=pre_solver_result,
    )

    # Defense-in-depth publishability enforcement at API boundary
    is_publishable = (
        mapped.is_publishable
        and mapped.mode == "STRICT"
        and mapped.is_valid
        and mapped.independent_validation_completed
        and validation_result.is_valid
        and validation_result.is_publishable
    )
    mapped.is_publishable = is_publishable

    # Step 9: Transactional PostgreSQL Persistence (never auto-publishes)
    persisted_run = persist_mapped_roster_run(
        db=db,
        mapped=mapped,
        region_code=request.region_code,
        roster_name=request.roster_name,
        created_by_user_id=created_by_user_id,
        created_by_employee_id=created_by_employee_id,
        pre_solver_result=pre_solver_result,
        model_config=model_config,
        prior_context=prior_context,
        solver_engine="v1",
    )

    return RosterGenerationResponse(
        roster_run_id=int(persisted_run.roster_run_id),
        roster_name=persisted_run.roster_name,
        solver_engine="v1",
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
        is_publishable=is_publishable,
        publishability_reason=mapped.publishability_reason,
        pre_solver_valid=pre_solver_result.is_valid,
        pre_solver_blocking_errors=[
            ValidationIssueResponse.model_validate(i) for i in pre_solver_result.blocking_errors
        ],
        pre_solver_warnings=[
            ValidationIssueResponse.model_validate(i) for i in pre_solver_result.warnings
        ],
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
        preference_outcomes=[
            RosterPreferenceOutcomeResponse.model_validate(po)
            for po in mapped.preference_outcomes
        ],
        summary=mapped.summary,
    )

