"""Roster Approval and Publishing Lifecycle Service (Module 3 Step 10D).

Implements controlled pod-level and operations-manager approvals, strict
pre-publishing independent validation, atomic publishing, and previous
published-roster superseding for the same scheduling month and region:
- Uses `roster_approvals` (Migration 0007) as the authoritative approval ledger.
- Supports `POD_LEAD` review restricted strictly to the lead's assigned pod(s),
  followed by `OPERATIONS_MANAGER` final approval and `ADMIN` oversight.
- Prevents duplicate or conflicting approvals and requires explicit rejection
  reasons while preserving full multi-round approval and audit history.
- Enforces live Step 6 independent validation (`validate_roster_solution`) right
  before publishing and uses deterministic PostgreSQL row locking
  (`SELECT ... FOR UPDATE`) to serialize concurrent publish operations.
"""

from datetime import date, datetime, timezone
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.auth import AppUser
from app.models.master import Employee, Pod
from app.models.roster import (
    RosterApproval,
    RosterAssignment,
    RosterChangeLog,
    RosterConflict,
    RosterDaySchedule,
    RosterReplacementOffObligation,
    RosterRun,
)
from app.schemas.roster_schemas import (
    PendingApprovalItemResponse,
    PendingApprovalsListResponse,
    RosterApprovalHistoryResponse,
    RosterApprovalRecordResponse,
    RosterApprovalSummaryResponse,
    RosterApproveRequest,
    RosterChangeLogResponse,
    RosterPublishRequest,
    RosterPublishResponse,
    RosterRejectRequest,
    RosterSubmitApprovalRequest,
)
from app.solver.data_loader import SchedulingInputData, load_scheduling_data
from app.solver.independent_validator import validate_roster_solution
from app.solver.lexicographic_solver import (
    ExtractedDaySchedule,
    ExtractedProcessAssignment,
    RosterSolveResult,
    SolverStatistics,
    StageExecutionResult,
)
from app.solver.model_builder import ModelConfig
from app.solver.orchestrator import _load_active_employee_qualifications
from app.solver.override_service import (
    _reconstruct_model_config,
    _reconstruct_prior_context_and_replacements,
)
from app.solver.persistence import _json_default
from app.solver.run_reader import (
    _derive_validation_and_publishability,
    _safe_parse_notes,
    get_roster_run_detail,
)


# =============================================================================
# DOMAIN EXCEPTIONS
# =============================================================================

class RosterApprovalNotFoundError(Exception):
    """Raised when a roster run or approval target does not exist."""


class RosterApprovalForbiddenError(Exception):
    """Raised when an actor attempts an unauthorized or cross-pod approval action."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class RosterApprovalConflictError(Exception):
    """Raised on lifecycle conflicts, duplicate approvals, immutability, or ordering violations."""

    def __init__(self, code: str, message: str, roster_run_id: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.roster_run_id = roster_run_id


class RosterApprovalValidationError(Exception):
    """Raised when a roster fails submission or publishing eligibility checks."""

    def __init__(
        self,
        code: str,
        message: str,
        roster_run_id: int,
        blockers: Optional[List[str]] = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.roster_run_id = roster_run_id
        self.blockers = blockers or []


# =============================================================================
# HELPERS
# =============================================================================

def _actor_snapshot(user: AppUser) -> str:
    return f"{user.username} ({user.role})"[:100]


def _to_approval_response(row: RosterApproval) -> RosterApprovalRecordResponse:
    pod = row.pod
    return RosterApprovalRecordResponse(
        approval_id=int(row.approval_id),
        roster_run_id=int(row.roster_run_id),
        submission_round=int(row.submission_round),
        approval_role=row.approval_role,
        pod_id=row.pod_id,
        pod_code=pod.pod_code if pod else None,
        pod_name=pod.pod_name if pod else None,
        decision=row.decision,
        approver_user_id=row.approver_user_id,
        approver_employee_id=row.approver_employee_id,
        approver_snapshot=row.approver_snapshot,
        submitted_by_user_id=row.submitted_by_user_id,
        submitted_by_snapshot=row.submitted_by_snapshot,
        submitted_at=row.submitted_at,
        decided_at=row.decided_at,
        comments=row.comments,
        created_at=row.created_at,
    )


def _derive_approval_round_state(
    approvals: List[RosterApproval],
    notes: Dict[str, Any],
    run_status: str,
) -> Tuple[str, int, List[RosterApproval], int, int, int, Optional[str]]:
    """Compute effective approval state and active round breakdown from DB rows."""
    if not approvals:
        if run_status == "PUBLISHED":
            return "PUBLISHED", 0, [], 0, 0, 0, None
        if run_status == "SUPERSEDED":
            return "SUPERSEDED", 0, [], 0, 0, 0, None
        return "NOT_SUBMITTED", 0, [], 0, 0, 0, None

    current_round = max(int(a.submission_round) for a in approvals)
    round_rows = [a for a in approvals if int(a.submission_round) == current_round]
    pod_rows = [a for a in round_rows if a.approval_role == "POD_LEAD"]
    ops_rows = [a for a in round_rows if a.approval_role in {"OPERATIONS_MANAGER", "ADMIN"}]

    req_pods = len(pod_rows)
    done_pods = sum(1 for a in pod_rows if a.decision == "APPROVED")
    pend_pods = sum(1 for a in pod_rows if a.decision == "PENDING")
    ops_decision = ops_rows[-1].decision if ops_rows else None

    if run_status == "PUBLISHED":
        eff_status = "PUBLISHED"
    elif run_status == "SUPERSEDED":
        eff_status = "SUPERSEDED"
    elif notes.get("approval_status") == "INVALIDATED":
        eff_status = "INVALIDATED"
    elif any(a.decision == "REJECTED" for a in round_rows):
        eff_status = "REJECTED"
    elif all(a.decision == "APPROVED" for a in round_rows):
        eff_status = "APPROVED"
    else:
        eff_status = "PENDING_APPROVAL"

    return eff_status, current_round, round_rows, req_pods, done_pods, pend_pods, ops_decision


def _collect_static_blockers(
    db: Session,
    run: RosterRun,
    notes: Dict[str, Any],
) -> List[str]:
    """Check non-lock eligibility blockers for submission or publishing."""
    blockers: List[str] = []
    if run.mode != "STRICT":
        blockers.append(f"Roster mode is '{run.mode}'; only STRICT rosters are eligible.")
    if run.status not in {"OPTIMAL", "FEASIBLE", "PUBLISHED"}:
        blockers.append(f"Roster status '{run.status}' is not eligible (must be OPTIMAL or FEASIBLE).")

    val_status, indep_done, is_valid, is_publishable, val_reason = _derive_validation_and_publishability(
        run, notes
    )
    if not indep_done:
        blockers.append("Independent roster validation has not completed.")
    if not is_valid:
        blockers.append(f"Independent validation failed (validation_status='{val_status}').")
    if not is_publishable and run.status != "SUPERSEDED":
        blockers.append(val_reason or "Roster is marked non-publishable.")

    sched_cnt = db.execute(
        select(RosterDaySchedule.day_schedule_id)
        .filter(RosterDaySchedule.roster_run_id == run.roster_run_id)
        .limit(1)
    ).first()
    if sched_cnt is None:
        blockers.append("Roster run contains zero daily schedules.")

    blocking_conflicts = db.scalars(
        select(RosterConflict).filter(
            RosterConflict.roster_run_id == run.roster_run_id,
        )
    ).all()
    hard_or_shortage = [
        c
        for c in blocking_conflicts
        if c.conflict_code == "COVERAGE_SHORTAGE_HEADCOUNT" or c.severity in {"ERROR", "CRITICAL"}
    ]
    if hard_or_shortage:
        blockers.append(
            f"Roster has {len(hard_or_shortage)} unresolved hard-constraint error(s) or coverage shortage(s)."
        )

    return blockers


def _verify_live_independent_validation_for_publish(
    db: Session,
    run: RosterRun,
    notes: Dict[str, Any],
) -> Tuple[str, bool, bool, List[str]]:
    """Independently re-validate persisted schedules, assignments, and obligations right before publish."""
    if str(notes.get("solver_engine") or "v1") == "v2":
        from app.solver_v2.lifecycle import verify_v2_live_validation_for_publish

        return verify_v2_live_validation_for_publish(
            db=db,
            run=run,
            notes=notes,
            reconstruct_prior_context_fn=_reconstruct_prior_context_and_replacements,
        )

    region_code = str(notes.get("region_code") or "IN-MH")
    year = run.roster_month.year
    month = run.roster_month.month

    data: SchedulingInputData = load_scheduling_data(
        session=db, year=year, month=month, region_code=region_code
    )
    employee_qualifications = _load_active_employee_qualifications(db)
    model_config: ModelConfig = _reconstruct_model_config(run.mode, notes)
    prior_context, saved_replacements = _reconstruct_prior_context_and_replacements(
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

    extracted_schedules: List[ExtractedDaySchedule] = []
    for row in sched_rows:
        eff_mins = int(round(float(row.assigned_hours or 0.0) * 60))
        sh = data.shifts.get(row.shift_id) if (row.status == "WORK" and row.shift_id) else None
        net_mins = sh.net_work_minutes if sh else 0
        net_hours = sh.net_work_hours if sh else 0.0
        buf_mins = max(0, net_mins - eff_mins) if (row.status == "WORK" and sh) else 0
        buf_hours = round(buf_mins / 60.0, 2) if (row.status == "WORK" and sh) else 0.0
        abs_rec = data.get_absence(row.employee_id, row.work_date)

        extracted_schedules.append(
            ExtractedDaySchedule(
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

    extracted_assignments: List[ExtractedProcessAssignment] = []
    for a in asg_rows:
        mins = int(round(float(a.assigned_hours or 0.0) * 60))
        role_val = a.assignment_role or data.get_assignment_role_label(
            a.employee_id, a.work_date, a.brand_id, a.process_id
        )
        extracted_assignments.append(
            ExtractedProcessAssignment(
                employee_id=a.employee_id,
                work_date=a.work_date,
                brand_id=a.brand_id,
                process_id=a.process_id,
                shift_id=a.shift_id,
                assignment_status=a.assignment_status,
                assigned_hours=round(mins / 60.0, 2),
                assigned_minutes=mins,
                is_backup=(role_val == "BACKUP"),
                assignment_role=role_val,
            )
        )

    stage_objs: List[StageExecutionResult] = []
    if isinstance(notes.get("stage_results"), list):
        for s_dict in notes["stage_results"]:
            if isinstance(s_dict, dict):
                try:
                    stage_objs.append(StageExecutionResult(**s_dict))
                except Exception:
                    pass
    stats_obj = SolverStatistics()
    if isinstance(notes.get("solver_statistics"), dict):
        try:
            stats_obj = SolverStatistics(**notes["solver_statistics"])
        except Exception:
            pass

    solve_res = RosterSolveResult(
        mode=run.mode,
        status=run.solver_status or run.status,
        has_solution=True,
        solver_feasible=bool(notes.get("solver_feasible", True)),
        solver_optimal=bool(notes.get("solver_optimal", run.solver_status == "OPTIMAL")),
        is_publishable=False,
        objective_value=float(run.objective_value) if run.objective_value is not None else None,
        runtime_seconds=float(run.solver_time_seconds or 0.0),
        stage_results=stage_objs,
        statistics=stats_obj,
        day_schedules=extracted_schedules,
        assignments=extracted_assignments,
        coverage_shortages=[],
        replacement_off_requirements=saved_replacements,
    )

    val_res = validate_roster_solution(
        data=data,
        solve_result=solve_res,
        model_config=model_config,
        prior_month_context=prior_context,
        employee_qualifications=employee_qualifications,
    )

    err_msgs: List[str] = [
        f"[{i.code}] {i.message}" for i in val_res.blocking_errors
    ]
    return val_res.validation_status, val_res.is_valid, val_res.is_publishable, err_msgs


def _load_owned_pod_ids(db: Session, user: AppUser) -> Set[str]:
    if not user.employee_id:
        return set()
    return set(
        db.scalars(
            select(Pod.pod_id).filter(Pod.lead_employee_id == user.employee_id)
        ).all()
    )


def _fetch_run_approvals(db: Session, roster_run_id: int) -> List[RosterApproval]:
    return list(
        db.scalars(
            select(RosterApproval)
            .options(joinedload(RosterApproval.pod))
            .filter(RosterApproval.roster_run_id == roster_run_id)
            .order_by(
                RosterApproval.submission_round.asc(),
                RosterApproval.approval_role.desc(),
                RosterApproval.pod_id.asc().nullslast(),
                RosterApproval.approval_id.asc(),
            )
        ).all()
    )


# =============================================================================
# PUBLIC STEP 10D SERVICE ENTRY POINTS
# =============================================================================

def submit_roster_for_approval(
    db: Session,
    roster_run_id: int,
    request: RosterSubmitApprovalRequest,
    current_user: AppUser,
) -> RosterApprovalSummaryResponse:
    """Validate eligibility and submit a STRICT solved roster run for approval."""
    try:
        run = db.scalars(
            select(RosterRun)
            .filter(RosterRun.roster_run_id == roster_run_id)
            .with_for_update()
        ).first()
        if run is None:
            raise RosterApprovalNotFoundError(f"Roster run {roster_run_id} was not found.")

        if run.status in {"PUBLISHED", "SUPERSEDED"}:
            raise RosterApprovalConflictError(
                "ROSTER_IMMUTABLE_STATUS",
                f"Roster run {roster_run_id} has status '{run.status}' and cannot be submitted for approval.",
                roster_run_id,
            )

        notes, _ = _safe_parse_notes(run.notes)
        blockers = _collect_static_blockers(db, run, notes)
        if blockers:
            raise RosterApprovalValidationError(
                "ROSTER_NOT_ELIGIBLE_FOR_APPROVAL",
                f"Roster run {roster_run_id} is not eligible for approval submission.",
                roster_run_id,
                blockers=blockers,
            )

        existing = list(
            db.scalars(
                select(RosterApproval)
                .filter(RosterApproval.roster_run_id == roster_run_id)
                .with_for_update()
            ).all()
        )
        eff_status, cur_round, _, _, _, _, _ = _derive_approval_round_state(
            existing, notes, run.status
        )
        if eff_status in {"PENDING_APPROVAL", "APPROVED"}:
            raise RosterApprovalConflictError(
                "APPROVAL_ALREADY_ACTIVE",
                f"Roster run {roster_run_id} is already '{eff_status}' in submission round {cur_round}.",
                roster_run_id,
            )

        new_round = cur_round + 1
        pod_ids = list(
            db.scalars(
                select(Employee.pod_id)
                .join(RosterDaySchedule, RosterDaySchedule.employee_id == Employee.employee_id)
                .filter(
                    RosterDaySchedule.roster_run_id == roster_run_id,
                    Employee.pod_id.isnot(None),
                )
                .distinct()
                .order_by(Employee.pod_id.asc())
            ).all()
        )
        pods_map: Dict[str, Pod] = {}
        if pod_ids:
            for p in db.scalars(select(Pod).filter(Pod.pod_id.in_(pod_ids))).all():
                pods_map[p.pod_id] = p

        now_utc = datetime.now(timezone.utc)
        submitter_snap = _actor_snapshot(current_user)
        new_rows: List[RosterApproval] = []
        for pid in pod_ids:
            pod_obj = pods_map.get(pid)
            new_rows.append(
                RosterApproval(
                    roster_run_id=roster_run_id,
                    pod_id=pid,
                    submission_round=new_round,
                    approver_employee_id=pod_obj.lead_employee_id if pod_obj else None,
                    approver_user_id=None,
                    approver_snapshot=None,
                    submitted_by_user_id=current_user.user_id,
                    submitted_by_snapshot=submitter_snap,
                    submitted_at=now_utc,
                    approval_role="POD_LEAD",
                    decision="PENDING",
                    comments=None,
                    decided_at=None,
                )
            )

        # Always add final OPERATIONS_MANAGER sign-off slot
        new_rows.append(
            RosterApproval(
                roster_run_id=roster_run_id,
                pod_id=None,
                submission_round=new_round,
                approver_employee_id=None,
                approver_user_id=None,
                approver_snapshot=None,
                submitted_by_user_id=current_user.user_id,
                submitted_by_snapshot=submitter_snap,
                submitted_at=now_utc,
                approval_role="OPERATIONS_MANAGER",
                decision="PENDING",
                comments=None,
                decided_at=None,
            )
        )
        db.add_all(new_rows)
        db.flush()

        updated_notes = dict(notes)
        updated_notes.update(
            {
                "approval_status": "PENDING_APPROVAL",
                "current_submission_round": new_round,
                "submitted_for_approval_at": now_utc.isoformat(),
                "submitted_for_approval_by": current_user.username,
            }
        )
        updated_notes.pop("approval_invalidated_at", None)
        run.notes = json.dumps(updated_notes, default=_json_default)

        clean_notes = request.notes.strip() if request.notes and request.notes.strip() else None
        db.add(
            RosterChangeLog(
                roster_run_id=roster_run_id,
                changed_by=current_user.employee_id,
                changed_by_user_id=current_user.user_id,
                changer_snapshot=submitter_snap,
                change_type="APPROVAL",
                entity_type="ROSTER_APPROVAL",
                entity_id=f"round-{new_round}",
                before_data={"approval_status": eff_status, "submission_round": cur_round},
                after_data={
                    "action": "SUBMIT_FOR_APPROVAL",
                    "approval_status": "PENDING_APPROVAL",
                    "submission_round": new_round,
                    "pod_ids": pod_ids,
                    "actor_role": current_user.role,
                },
                reason=clean_notes,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return get_roster_approval_summary(db=db, roster_run_id=roster_run_id, include_roster_detail=True)


def list_pending_approvals(
    db: Session,
    current_user: AppUser,
    *,
    pod_id: Optional[str] = None,
    approval_role: Optional[str] = None,
    roster_run_id: Optional[int] = None,
) -> PendingApprovalsListResponse:
    """List pending approval slots visible to the caller with actionability flags."""
    query = (
        select(RosterApproval)
        .join(RosterRun, RosterApproval.roster_run_id == RosterRun.roster_run_id)
        .options(joinedload(RosterApproval.roster_run), joinedload(RosterApproval.pod))
        .filter(
            RosterApproval.decision == "PENDING",
            RosterRun.status.in_(("OPTIMAL", "FEASIBLE")),
        )
        .order_by(RosterRun.created_at.desc(), RosterApproval.approval_id.asc())
    )
    if pod_id is not None:
        query = query.filter(RosterApproval.pod_id == pod_id)
    if approval_role is not None:
        query = query.filter(RosterApproval.approval_role == approval_role)
    if roster_run_id is not None:
        query = query.filter(RosterApproval.roster_run_id == roster_run_id)

    pending_rows = list(db.scalars(query).all())
    owned_pods = _load_owned_pod_ids(db, current_user) if current_user.role == "POD_LEAD" else set()

    # Load all approvals per referenced run once so we filter cleanly to active un-rejected latest rounds
    run_ids = sorted({int(r.roster_run_id) for r in pending_rows})
    round_state_by_run: Dict[int, Tuple[str, int, int]] = {}
    if run_ids:
        all_run_apprs = list(
            db.scalars(
                select(RosterApproval).filter(RosterApproval.roster_run_id.in_(run_ids))
            ).all()
        )
        apprs_by_run: Dict[int, List[RosterApproval]] = {}
        for a in all_run_apprs:
            apprs_by_run.setdefault(int(a.roster_run_id), []).append(a)
        for r_row in pending_rows:
            rid = int(r_row.roster_run_id)
            if rid in round_state_by_run:
                continue
            r_notes, _ = _safe_parse_notes(r_row.roster_run.notes)
            eff_st, cur_rd, _, _, _, pend_pods, _ = _derive_approval_round_state(
                apprs_by_run.get(rid, []), r_notes, r_row.roster_run.status
            )
            round_state_by_run[rid] = (eff_st, cur_rd, pend_pods)

    items: List[PendingApprovalItemResponse] = []
    for row in pending_rows:
        rid = int(row.roster_run_id)
        eff_st, cur_rd, pend_pods = round_state_by_run.get(rid, ("PENDING_APPROVAL", 1, 0))
        if eff_st != "PENDING_APPROVAL" or int(row.submission_round) != cur_rd:
            continue

        if current_user.role == "POD_LEAD":
            if row.approval_role != "POD_LEAD" or not row.pod_id or row.pod_id not in owned_pods:
                continue
            can_act = True
        elif current_user.role == "OPERATIONS_MANAGER":
            can_act = (row.approval_role == "OPERATIONS_MANAGER" and pend_pods == 0)
        else:  # ADMIN oversight
            can_act = (
                row.approval_role == "POD_LEAD"
                or (row.approval_role in {"OPERATIONS_MANAGER", "ADMIN"} and pend_pods == 0)
            )

        run_obj = row.roster_run
        r_notes, _ = _safe_parse_notes(run_obj.notes)
        _, _, _, is_pub, _ = _derive_validation_and_publishability(run_obj, r_notes)
        base = _to_approval_response(row)
        items.append(
            PendingApprovalItemResponse(
                **base.model_dump(),
                roster_name=run_obj.roster_name,
                roster_month=run_obj.roster_month,
                year=run_obj.roster_month.year,
                month=run_obj.roster_month.month,
                mode=run_obj.mode,
                run_status=run_obj.status,
                region_code=str(r_notes.get("region_code") or "IN-MH"),
                is_publishable=is_pub,
                can_current_user_act=can_act,
                roster_detail_path=f"/api/v1/rosters/runs/{rid}",
            )
        )

    return PendingApprovalsListResponse(total=len(items), items=items)


def get_roster_approval_summary(
    db: Session,
    roster_run_id: int,
    *,
    include_roster_detail: bool = True,
) -> RosterApprovalSummaryResponse:
    """Return current approval state, publishability blockers, and optional full roster detail."""
    run = db.get(RosterRun, roster_run_id)
    if run is None:
        raise RosterApprovalNotFoundError(f"Roster run {roster_run_id} was not found.")

    notes, _ = _safe_parse_notes(run.notes)
    _, _, is_valid, is_pub, val_reason = _derive_validation_and_publishability(run, notes)
    approvals = _fetch_run_approvals(db, roster_run_id)
    eff_status, cur_round, round_rows, req_pods, done_pods, pend_pods, ops_decision = (
        _derive_approval_round_state(approvals, notes, run.status)
    )

    blockers = _collect_static_blockers(db, run, notes)
    if run.status in {"PUBLISHED", "SUPERSEDED"}:
        blockers.append(f"Roster run already has terminal status '{run.status}'.")
    if cur_round == 0:
        blockers.append("Roster run has not been submitted for approval.")
    elif eff_status == "REJECTED":
        blockers.append(f"Submission round {cur_round} was REJECTED and must be resubmitted.")
    elif eff_status == "INVALIDATED":
        blockers.append("Prior approvals were invalidated by a manual edit; resubmit for approval.")
    else:
        if pend_pods > 0:
            blockers.append(f"{pend_pods} pod-level approval(s) remain PENDING.")
        if ops_decision != "APPROVED":
            blockers.append("Operations Manager final approval is PENDING.")

    can_submit = (
        run.status in {"OPTIMAL", "FEASIBLE"}
        and run.mode == "STRICT"
        and eff_status in {"NOT_SUBMITTED", "REJECTED", "INVALIDATED"}
        and len(_collect_static_blockers(db, run, notes)) == 0
    )
    can_publish = (
        run.status in {"OPTIMAL", "FEASIBLE"}
        and len(blockers) == 0
        and eff_status == "APPROVED"
    )

    detail_obj = get_roster_run_detail(db=db, roster_run_id=roster_run_id) if include_roster_detail else None

    return RosterApprovalSummaryResponse(
        roster_run_id=int(run.roster_run_id),
        roster_name=run.roster_name,
        solver_engine=str(notes.get("solver_engine") or "v1"),
        roster_month=run.roster_month,
        year=run.roster_month.year,
        month=run.roster_month.month,
        mode=run.mode,
        run_status=run.status,
        published_at=run.published_at,
        approval_status=eff_status,
        current_submission_round=cur_round,
        is_valid=is_valid,
        is_publishable=is_pub,
        publishability_reason=val_reason,
        required_pod_approvals=req_pods,
        completed_pod_approvals=done_pods,
        pending_pod_approvals=pend_pods,
        ops_approval_decision=ops_decision,
        can_submit=can_submit,
        can_publish=can_publish,
        publishing_blockers=blockers,
        current_round_approvals=[_to_approval_response(a) for a in round_rows],
        roster_detail=detail_obj,
    )


def _apply_approval_decision(
    db: Session,
    roster_run_id: int,
    *,
    decision: str,
    pod_id: Optional[str],
    comments_or_reason: Optional[str],
    current_user: AppUser,
) -> RosterApprovalSummaryResponse:
    """Shared transactional handler for APPROVE and REJECT with pod & role guards."""
    try:
        run = db.scalars(
            select(RosterRun)
            .filter(RosterRun.roster_run_id == roster_run_id)
            .with_for_update()
        ).first()
        if run is None:
            raise RosterApprovalNotFoundError(f"Roster run {roster_run_id} was not found.")

        if run.status in {"PUBLISHED", "SUPERSEDED"}:
            raise RosterApprovalConflictError(
                "ROSTER_IMMUTABLE_STATUS",
                f"Roster run {roster_run_id} is {run.status} and approval state cannot be changed.",
                roster_run_id,
            )

        if run.mode != "STRICT" or run.status not in {"OPTIMAL", "FEASIBLE"}:
            raise RosterApprovalValidationError(
                "RUN_NOT_APPROVABLE",
                f"Roster run {roster_run_id} (mode={run.mode}, status={run.status}) cannot be reviewed.",
                roster_run_id,
            )

        approvals = list(
            db.scalars(
                select(RosterApproval)
                .filter(RosterApproval.roster_run_id == roster_run_id)
                .order_by(RosterApproval.submission_round.asc(), RosterApproval.approval_id.asc())
                .with_for_update()
            ).all()
        )
        notes, _ = _safe_parse_notes(run.notes)
        eff_status, cur_round, round_rows, _, _, _, _ = _derive_approval_round_state(
            approvals, notes, run.status
        )
        if cur_round == 0:
            raise RosterApprovalValidationError(
                "APPROVAL_NOT_SUBMITTED",
                f"Roster run {roster_run_id} has not been submitted for approval.",
                roster_run_id,
            )
        if eff_status == "REJECTED":
            raise RosterApprovalConflictError(
                "APPROVAL_ROUND_ALREADY_REJECTED",
                f"Submission round {cur_round} is already REJECTED; resubmit before further decisions.",
                roster_run_id,
            )
        if eff_status == "INVALIDATED":
            raise RosterApprovalConflictError(
                "APPROVAL_INVALIDATED",
                f"Submission round {cur_round} was invalidated by edits; resubmit before approving.",
                roster_run_id,
            )

        pod_rows = [r for r in round_rows if r.approval_role == "POD_LEAD"]
        ops_row = next((r for r in round_rows if r.approval_role == "OPERATIONS_MANAGER"), None)

        target_slot: Optional[RosterApproval] = None
        if current_user.role == "POD_LEAD":
            owned_pods = _load_owned_pod_ids(db, current_user)
            if not owned_pods:
                raise RosterApprovalForbiddenError(
                    "POD_LEAD_NO_ASSIGNED_POD",
                    f"User '{current_user.username}' is not assigned as lead of any Pod.",
                )
            resolved_pod_id = pod_id
            if resolved_pod_id is not None:
                if resolved_pod_id not in owned_pods:
                    raise RosterApprovalForbiddenError(
                        "POD_LEAD_CROSS_POD_FORBIDDEN",
                        (
                            f"Pod Lead '{current_user.username}' is only assigned to pod(s) "
                            f"{sorted(owned_pods)} and cannot {decision.lower()} pod '{resolved_pod_id}'."
                        ),
                    )
            else:
                matching_owned = [r.pod_id for r in pod_rows if r.pod_id in owned_pods]
                if len(matching_owned) == 1:
                    resolved_pod_id = matching_owned[0]
                elif len(owned_pods) == 1:
                    resolved_pod_id = next(iter(owned_pods))
                else:
                    raise RosterApprovalValidationError(
                        "POD_ID_REQUIRED",
                        "Pod Lead leads multiple pods; specify explicit `pod_id`.",
                        roster_run_id,
                    )

            target_slot = next((r for r in pod_rows if r.pod_id == resolved_pod_id), None)
            if target_slot is None:
                raise RosterApprovalNotFoundError(
                    f"No POD_LEAD approval slot found for pod '{resolved_pod_id}' on run {roster_run_id}."
                )

        elif current_user.role == "OPERATIONS_MANAGER":
            if pod_id is not None:
                raise RosterApprovalForbiddenError(
                    "OPS_CROSS_ROLE_POD_APPROVAL_FORBIDDEN",
                    "OPERATIONS_MANAGER performs final run approval rather than pod-scoped POD_LEAD sign-off.",
                )
            if decision == "APPROVED" and any(r.decision != "APPROVED" for r in pod_rows):
                raise RosterApprovalConflictError(
                    "POD_APPROVALS_PENDING",
                    "Cannot grant final Operations Manager approval while pod-level approvals are still pending.",
                    roster_run_id,
                )
            target_slot = ops_row

        elif current_user.role == "ADMIN":
            if pod_id is not None:
                target_slot = next((r for r in pod_rows if r.pod_id == pod_id), None)
                if target_slot is None:
                    raise RosterApprovalNotFoundError(
                        f"No POD_LEAD approval slot found for pod '{pod_id}' on run {roster_run_id}."
                    )
            else:
                if decision == "APPROVED" and any(r.decision != "APPROVED" for r in pod_rows):
                    raise RosterApprovalConflictError(
                        "POD_APPROVALS_PENDING",
                        "Cannot grant final approval while pod-level approvals remain pending.",
                        roster_run_id,
                    )
                target_slot = ops_row

        if target_slot is None:
            raise RosterApprovalNotFoundError(
                f"Target approval slot for role '{current_user.role}' on run {roster_run_id} was not found."
            )

        if target_slot.decision != "PENDING":
            raise RosterApprovalConflictError(
                "DUPLICATE_APPROVAL_NOT_ALLOWED",
                (
                    f"Approval slot #{target_slot.approval_id} ({target_slot.approval_role}"
                    f"{'/' + target_slot.pod_id if target_slot.pod_id else ''}) "
                    f"was already decided as '{target_slot.decision}'."
                ),
                roster_run_id,
            )

        now_utc = datetime.now(timezone.utc)
        actor_snap = _actor_snapshot(current_user)
        clean_comment = comments_or_reason.strip() if comments_or_reason and comments_or_reason.strip() else None

        prev_decision = target_slot.decision
        target_slot.decision = decision
        target_slot.approver_user_id = current_user.user_id
        target_slot.approver_employee_id = current_user.employee_id
        target_slot.approver_snapshot = actor_snap
        target_slot.comments = clean_comment
        target_slot.decided_at = now_utc

        new_eff_status, _, _, _, _, _, _ = _derive_approval_round_state(
            approvals, notes, run.status
        )
        updated_notes = dict(notes)
        updated_notes["approval_status"] = new_eff_status
        updated_notes["last_approval_action_at"] = now_utc.isoformat()
        updated_notes["last_approval_action_by"] = current_user.username
        if decision == "REJECTED":
            updated_notes["last_rejection_reason"] = clean_comment
        run.notes = json.dumps(updated_notes, default=_json_default)

        db.add(
            RosterChangeLog(
                roster_run_id=roster_run_id,
                changed_by=current_user.employee_id,
                changed_by_user_id=current_user.user_id,
                changer_snapshot=actor_snap,
                change_type="APPROVAL",
                entity_type="ROSTER_APPROVAL",
                entity_id=str(target_slot.approval_id)[:50],
                before_data={
                    "approval_id": int(target_slot.approval_id),
                    "submission_round": cur_round,
                    "approval_role": target_slot.approval_role,
                    "pod_id": target_slot.pod_id,
                    "decision": prev_decision,
                    "approval_status": eff_status,
                },
                after_data={
                    "approval_id": int(target_slot.approval_id),
                    "submission_round": cur_round,
                    "approval_role": target_slot.approval_role,
                    "pod_id": target_slot.pod_id,
                    "decision": decision,
                    "approval_status": new_eff_status,
                    "actor_user_id": current_user.user_id,
                    "actor_role": current_user.role,
                    "decided_at": now_utc.isoformat(),
                },
                reason=clean_comment,
            )
        )

        db.commit()
    except Exception:
        db.rollback()
        raise

    return get_roster_approval_summary(db=db, roster_run_id=roster_run_id, include_roster_detail=True)


def approve_roster_run(
    db: Session,
    roster_run_id: int,
    request: RosterApproveRequest,
    current_user: AppUser,
) -> RosterApprovalSummaryResponse:
    """Record a POD_LEAD, OPERATIONS_MANAGER, or ADMIN approval."""
    return _apply_approval_decision(
        db=db,
        roster_run_id=roster_run_id,
        decision="APPROVED",
        pod_id=request.pod_id,
        comments_or_reason=request.comments,
        current_user=current_user,
    )


def reject_roster_run(
    db: Session,
    roster_run_id: int,
    request: RosterRejectRequest,
    current_user: AppUser,
) -> RosterApprovalSummaryResponse:
    """Reject a submitted roster run with a mandatory reason."""
    return _apply_approval_decision(
        db=db,
        roster_run_id=roster_run_id,
        decision="REJECTED",
        pod_id=request.pod_id,
        comments_or_reason=request.reason,
        current_user=current_user,
    )


def get_roster_approval_history(
    db: Session,
    roster_run_id: int,
) -> RosterApprovalHistoryResponse:
    """Retrieve complete chronological approval decisions and APPROVAL/PUBLISH audit logs."""
    run = db.get(RosterRun, roster_run_id)
    if run is None:
        raise RosterApprovalNotFoundError(f"Roster run {roster_run_id} was not found.")

    notes, _ = _safe_parse_notes(run.notes)
    approvals = _fetch_run_approvals(db, roster_run_id)
    eff_status, cur_round, _, _, _, _, _ = _derive_approval_round_state(
        approvals, notes, run.status
    )

    logs = list(
        db.scalars(
            select(RosterChangeLog)
            .filter(
                RosterChangeLog.roster_run_id == roster_run_id,
                RosterChangeLog.change_type.in_(("APPROVAL", "PUBLISH")),
            )
            .order_by(RosterChangeLog.created_at.asc(), RosterChangeLog.change_log_id.asc())
        ).all()
    )

    return RosterApprovalHistoryResponse(
        roster_run_id=int(run.roster_run_id),
        current_submission_round=cur_round,
        approval_status=eff_status,
        approvals=[_to_approval_response(a) for a in approvals],
        audit_logs=[RosterChangeLogResponse.model_validate(cl) for cl in logs],
    )


def publish_roster_run(
    db: Session,
    roster_run_id: int,
    request: RosterPublishRequest,
    current_user: AppUser,
) -> RosterPublishResponse:
    """Independently re-validate, supersede prior published run, and publish atomically."""
    try:
        # First lock the target run to read its roster_month consistently
        target_peek = db.scalars(
            select(RosterRun)
            .filter(RosterRun.roster_run_id == roster_run_id)
            .with_for_update()
        ).first()
        if target_peek is None:
            raise RosterApprovalNotFoundError(f"Roster run {roster_run_id} was not found.")

        # Lock all runs for the same scheduling month in ascending ID order so concurrent
        # publishing calls for the same period serialize cleanly without deadlocks.
        month_runs = list(
            db.scalars(
                select(RosterRun)
                .filter(RosterRun.roster_month == target_peek.roster_month)
                .order_by(RosterRun.roster_run_id.asc())
                .with_for_update()
            ).all()
        )
        run = next(r for r in month_runs if int(r.roster_run_id) == roster_run_id)

        if run.status == "PUBLISHED":
            raise RosterApprovalConflictError(
                "ROSTER_ALREADY_PUBLISHED",
                f"Roster run {roster_run_id} is already PUBLISHED.",
                roster_run_id,
            )
        if run.status == "SUPERSEDED":
            raise RosterApprovalConflictError(
                "ROSTER_SUPERSEDED",
                f"Roster run {roster_run_id} is SUPERSEDED and cannot be republished.",
                roster_run_id,
            )

        notes, _ = _safe_parse_notes(run.notes)
        blockers = _collect_static_blockers(db, run, notes)
        if blockers:
            raise RosterApprovalValidationError(
                "ROSTER_NOT_PUBLISHABLE",
                f"Roster run {roster_run_id} failed pre-publishing checks: {'; '.join(blockers)}",
                roster_run_id,
                blockers=blockers,
            )

        approvals = _fetch_run_approvals(db, roster_run_id)
        eff_status, cur_round, round_rows, _, _, pend_pods, ops_decision = (
            _derive_approval_round_state(approvals, notes, run.status)
        )
        if cur_round == 0:
            raise RosterApprovalValidationError(
                "APPROVAL_NOT_SUBMITTED",
                f"Roster run {roster_run_id} must be submitted and approved before publishing.",
                roster_run_id,
                blockers=["No approval submission exists for this roster run."],
            )
        if eff_status != "APPROVED":
            pending_reasons: List[str] = []
            if eff_status == "REJECTED":
                pending_reasons.append(f"Submission round {cur_round} is REJECTED.")
            if eff_status == "INVALIDATED":
                pending_reasons.append("Approvals were invalidated by a manual edit; resubmit and re-approve.")
            if pend_pods > 0:
                pending_reasons.append(f"{pend_pods} pod-level approval(s) remain PENDING.")
            if ops_decision != "APPROVED":
                pending_reasons.append("Operations Manager final approval is PENDING.")
            raise RosterApprovalValidationError(
                "REQUIRED_APPROVALS_INCOMPLETE",
                f"Cannot publish roster run {roster_run_id}: {'; '.join(pending_reasons)}",
                roster_run_id,
                blockers=pending_reasons,
            )

        # Live independent validation right before publishing (never trust stale flags alone)
        live_val_status, live_valid, live_pub, live_errs = _verify_live_independent_validation_for_publish(
            db=db, run=run, notes=notes
        )
        if not live_valid or not live_pub or live_errs:
            raise RosterApprovalValidationError(
                "INDEPENDENT_VALIDATION_FAILED_ON_PUBLISH",
                (
                    f"Live independent validation failed before publishing run {roster_run_id} "
                    f"(validation_status={live_val_status})."
                ),
                roster_run_id,
                blockers=live_errs or ["Independent validation did not mark roster publishable."],
            )

        region_code = str(notes.get("region_code") or "IN-MH")
        now_utc = datetime.now(timezone.utc)
        actor_snap = _actor_snapshot(current_user)
        clean_notes = request.notes.strip() if request.notes and request.notes.strip() else None

        # Identify and supersede existing PUBLISHED runs for the same (roster_month, region_code)
        superseded_ids: List[int] = []
        for other in month_runs:
            if int(other.roster_run_id) == roster_run_id or other.status != "PUBLISHED":
                continue
            other_notes, _ = _safe_parse_notes(other.notes)
            other_region = str(other_notes.get("region_code") or "IN-MH")
            if other_region != region_code:
                continue

            other.status = "SUPERSEDED"
            other_updated_notes = dict(other_notes)
            other_updated_notes.update(
                {
                    "approval_status": "SUPERSEDED",
                    "is_publishable": False,
                    "superseded_by_roster_run_id": roster_run_id,
                    "superseded_at": now_utc.isoformat(),
                    "superseded_by": current_user.username,
                }
            )
            other.notes = json.dumps(other_updated_notes, default=_json_default)
            superseded_ids.append(int(other.roster_run_id))

            db.add(
                RosterChangeLog(
                    roster_run_id=int(other.roster_run_id),
                    changed_by=current_user.employee_id,
                    changed_by_user_id=current_user.user_id,
                    changer_snapshot=actor_snap,
                    change_type="PUBLISH",
                    entity_type="ROSTER_RUN",
                    entity_id=str(other.roster_run_id),
                    before_data={"status": "PUBLISHED", "roster_run_id": int(other.roster_run_id)},
                    after_data={
                        "status": "SUPERSEDED",
                        "superseded_by_roster_run_id": roster_run_id,
                        "actor_user_id": current_user.user_id,
                        "actor_role": current_user.role,
                    },
                    reason=f"Superseded by publishing roster run {roster_run_id}.",
                )
            )

        prev_status = run.status
        run.status = "PUBLISHED"
        run.published_at = now_utc

        updated_notes = dict(notes)
        updated_notes.update(
            {
                "approval_status": "PUBLISHED",
                "validation_status": live_val_status,
                "independent_validation_completed": True,
                "is_valid": True,
                "is_publishable": True,
                "published_at": now_utc.isoformat(),
                "published_by_user_id": current_user.user_id,
                "published_by_username": current_user.username,
                "superseded_run_ids": superseded_ids,
            }
        )
        run.notes = json.dumps(updated_notes, default=_json_default)

        pub_log = RosterChangeLog(
            roster_run_id=roster_run_id,
            changed_by=current_user.employee_id,
            changed_by_user_id=current_user.user_id,
            changer_snapshot=actor_snap,
            change_type="PUBLISH",
            entity_type="ROSTER_RUN",
            entity_id=str(roster_run_id),
            before_data={"status": prev_status, "approval_status": eff_status},
            after_data={
                "status": "PUBLISHED",
                "approval_status": "PUBLISHED",
                "published_at": now_utc.isoformat(),
                "superseded_run_ids": superseded_ids,
                "actor_user_id": current_user.user_id,
                "actor_role": current_user.role,
            },
            reason=clean_notes,
        )
        db.add(pub_log)

        db.commit()
        db.refresh(run)
        db.refresh(pub_log)
    except Exception:
        db.rollback()
        raise

    return RosterPublishResponse(
        roster_run_id=int(run.roster_run_id),
        roster_name=run.roster_name,
        solver_engine=str(notes.get("solver_engine") or "v1"),
        roster_month=run.roster_month,
        year=run.roster_month.year,
        month=run.roster_month.month,
        region_code=region_code,
        status=run.status,
        published_at=run.published_at,
        superseded_run_ids=superseded_ids,
        validation_status=live_val_status,
        is_valid=True,
        is_publishable=True,
        approval_status="PUBLISHED",
        approvals=[_to_approval_response(a) for a in round_rows],
        change_log=RosterChangeLogResponse.model_validate(pub_log),
    )
