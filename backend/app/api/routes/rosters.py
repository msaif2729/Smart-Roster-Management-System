"""FastAPI routes for Module 3 Roster Generation, Retrieval, Overrides, Replacement Offs, Approval & Publishing (Steps 8-10D)."""

import logging
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_read_access, require_write_access
from app.db.session import get_db
from app.models.auth import AppUser
from app.schemas.roster_schemas import (
    PendingApprovalsListResponse,
    ReplacementOffItemResponse,
    ReplacementOffListResponse,
    ReplacementOffResolutionResponse,
    ReplacementOffSelectRequest,
    RosterApprovalHistoryResponse,
    RosterApprovalSummaryResponse,
    RosterApproveRequest,
    RosterGenerationRequest,
    RosterGenerationResponse,
    RosterOverrideResponse,
    RosterOverridesRequest,
    RosterPublishRequest,
    RosterPublishResponse,
    RosterRejectRequest,
    RosterRunDetailResponse,
    RosterRunListResponse,
    RosterSubmitApprovalRequest,
    ValidationIssueResponse,
)
from app.solver.approval_service import (
    RosterApprovalConflictError,
    RosterApprovalForbiddenError,
    RosterApprovalNotFoundError,
    RosterApprovalValidationError,
    approve_roster_run,
    get_roster_approval_history,
    get_roster_approval_summary,
    list_pending_approvals,
    publish_roster_run,
    reject_roster_run,
    submit_roster_for_approval,
)
from app.solver.model_builder import PreSolverValidationError
from app.solver.orchestrator import generate_roster_workflow
from app.solver_v2.orchestrator import (
    V2InvalidRosterPersistenceError,
    generate_v2_roster_workflow,
)
from app.solver.override_service import (
    RosterImmutableError,
    RosterOverrideValidationError,
    RosterRunNotFoundError,
    apply_roster_overrides,
)
from app.solver.replacement_off_service import (
    ReplacementOffConflictError,
    ReplacementOffNotFoundError,
    ReplacementOffValidationError,
    get_replacement_off_detail,
    list_run_replacement_offs,
    select_replacement_off_date,
)
from app.solver.run_reader import get_roster_run_detail, list_roster_runs

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rosters", tags=["Roster Generation"])


@router.post(
    "/generate",
    response_model=RosterGenerationResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute Module 3 roster generation pipeline and persist run atomically",
)
def generate_roster(
    payload: RosterGenerationRequest,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db),
):
    """Run selected roster generation pipeline (V1 default or explicit V2), persist atomically, and return outputs."""
    try:
        if payload.solver_engine == "v2":
            return generate_v2_roster_workflow(
                db=db,
                request=payload,
                created_by_user_id=current_user.user_id,
                created_by_employee_id=current_user.employee_id,
            )
        return generate_roster_workflow(
            db=db,
            request=payload,
            created_by_user_id=current_user.user_id,
            created_by_employee_id=current_user.employee_id,
        )
    except PreSolverValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "PRE_SOLVER_VALIDATION_FAILED",
                "message": str(exc),
                "roster_run_id": getattr(exc, "roster_run_id", None),
                "is_valid": False,
                "is_publishable": False,
                "error_count": len(exc.validation_result.blocking_errors),
                "warning_count": len(exc.validation_result.warnings),
                "errors": [
                    ValidationIssueResponse.model_validate(i).model_dump(mode="json")
                    for i in exc.validation_result.blocking_errors
                ],
                "warnings": [
                    ValidationIssueResponse.model_validate(i).model_dump(mode="json")
                    for i in exc.validation_result.warnings
                ],
            },
        ) from exc
    except V2InvalidRosterPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_V2_ROSTER_RESULT",
                "message": str(exc),
                "is_valid": False,
                "is_publishable": False,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_GENERATION_CONFIGURATION",
                "message": str(exc),
                "is_valid": False,
                "is_publishable": False,
            },
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected failure during /api/v1/rosters/generate")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "ROSTER_GENERATION_INTERNAL_ERROR",
                "message": "Unexpected error occurred during roster generation.",
                "is_valid": False,
                "is_publishable": False,
            },
        ) from exc


@router.get(
    "/runs",
    response_model=RosterRunListResponse,
    status_code=status.HTTP_200_OK,
    summary="List persisted Module 3 roster runs with filters and pagination",
)
def get_roster_runs(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    month: Optional[int] = Query(default=None, ge=1, le=12),
    mode: Optional[Literal["STRICT", "DIAGNOSTIC"]] = Query(default=None),
    run_status: Optional[
        Literal[
            "DRAFT",
            "GENERATING",
            "FEASIBLE",
            "OPTIMAL",
            "INFEASIBLE",
            "FAILED",
            "PUBLISHED",
            "SUPERSEDED",
        ]
    ] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Return paginated roster run summaries ordered newest-first without loading child rows."""
    _ = current_user
    return list_roster_runs(
        db=db,
        year=year,
        month=month,
        mode=mode,
        status=run_status,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/runs/{roster_run_id}",
    response_model=RosterRunDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve complete details of a persisted roster run",
)
def get_roster_run_by_id(
    roster_run_id: int,
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Return full saved schedule, assignments, coverage, workloads, ledgers, and conflicts for a run."""
    _ = current_user
    detail = get_roster_run_detail(db=db, roster_run_id=roster_run_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "ROSTER_RUN_NOT_FOUND",
                "message": f"Roster run {roster_run_id} was not found.",
            },
        )
    return detail


@router.put(
    "/runs/{roster_run_id}/overrides",
    response_model=RosterOverrideResponse,
    status_code=status.HTTP_200_OK,
    summary="Apply manual roster overrides, re-validate independently, and persist atomically",
)
def override_roster_run(
    roster_run_id: int,
    payload: RosterOverridesRequest,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db),
):
    """Validate manual roster changes against hard constraints and persist with change-log auditing."""
    try:
        return apply_roster_overrides(
            db=db,
            roster_run_id=roster_run_id,
            request=payload,
            current_user=current_user,
        )
    except RosterRunNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "ROSTER_RUN_NOT_FOUND",
                "message": str(exc),
            },
        ) from exc
    except RosterImmutableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ROSTER_ALREADY_PUBLISHED",
                "message": str(exc),
                "roster_run_id": exc.roster_run_id,
                "is_publishable": False,
            },
        ) from exc
    except RosterOverrideValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.to_detail(),
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected failure during /api/v1/rosters/runs/%s/overrides", roster_run_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "ROSTER_OVERRIDE_INTERNAL_ERROR",
                "message": "Unexpected error occurred while saving manual roster overrides.",
                "is_valid": False,
                "is_publishable": False,
            },
        ) from exc


# =============================================================================
# STEP 10C: REPLACEMENT WEEKLY-OFF MANAGEMENT ROUTES
# =============================================================================

@router.get(
    "/runs/{roster_run_id}/replacement-offs",
    response_model=ReplacementOffListResponse,
    status_code=status.HTTP_200_OK,
    summary="List replacement weekly-off obligations and live candidate dates for a roster run",
)
def get_run_replacement_offs(
    roster_run_id: int,
    status_filter: Optional[Literal["PENDING_MANAGER_SELECTION", "RESOLVED"]] = Query(
        default=None, alias="status"
    ),
    employee_id: Optional[str] = Query(default=None, min_length=1, max_length=20),
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Retrieve pending or resolved replacement weekly-off obligations with live candidate validation."""
    _ = current_user
    try:
        return list_run_replacement_offs(
            db=db,
            roster_run_id=roster_run_id,
            status_filter=status_filter,
            employee_id=employee_id,
        )
    except ReplacementOffNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ROSTER_RUN_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.get(
    "/runs/{roster_run_id}/replacement-offs/{obligation_id}",
    response_model=ReplacementOffItemResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve a single replacement weekly-off obligation and candidate date diagnostics",
)
def get_single_replacement_off(
    roster_run_id: int,
    obligation_id: int,
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Return authoritative obligation detail and live candidate feasibility checks."""
    _ = current_user
    try:
        return get_replacement_off_detail(
            db=db,
            roster_run_id=roster_run_id,
            obligation_id=obligation_id,
        )
    except ReplacementOffNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "REPLACEMENT_OFF_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.post(
    "/runs/{roster_run_id}/replacement-offs/{obligation_id}/select",
    response_model=ReplacementOffResolutionResponse,
    status_code=status.HTTP_200_OK,
    summary="Validate and assign a replacement weekly-off date atomically",
)
def select_replacement_off(
    roster_run_id: int,
    obligation_id: int,
    payload: ReplacementOffSelectRequest,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db),
):
    """Validate and apply manager selection of a replacement weekly-off date atomically."""
    try:
        return select_replacement_off_date(
            db=db,
            roster_run_id=roster_run_id,
            obligation_id=obligation_id,
            request=payload,
            current_user=current_user,
        )
    except ReplacementOffNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "REPLACEMENT_OFF_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ReplacementOffConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": exc.code,
                "message": exc.message,
                "roster_run_id": exc.roster_run_id,
                "obligation_id": exc.obligation_id,
                "is_publishable": False,
            },
        ) from exc
    except ReplacementOffValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.to_detail(),
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "Unexpected failure during /api/v1/rosters/runs/%s/replacement-offs/%s/select",
            roster_run_id,
            obligation_id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "REPLACEMENT_OFF_INTERNAL_ERROR",
                "message": "Unexpected error occurred while selecting replacement weekly-off date.",
                "is_valid": False,
                "is_publishable": False,
            },
        ) from exc


# =============================================================================
# STEP 10D: ROSTER APPROVAL & PUBLISHING LIFECYCLE ROUTES
# =============================================================================

@router.get(
    "/approvals/pending",
    response_model=PendingApprovalsListResponse,
    status_code=status.HTTP_200_OK,
    summary="List pending roster approval slots awaiting review",
)
def get_pending_approvals(
    pod_id: Optional[str] = Query(default=None, min_length=1, max_length=20),
    approval_role: Optional[Literal["POD_LEAD", "OPERATIONS_MANAGER", "ADMIN"]] = Query(default=None),
    roster_run_id: Optional[int] = Query(default=None, ge=1),
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Retrieve pending approvals scoped cleanly by user role (POD_LEAD sees assigned pods)."""
    return list_pending_approvals(
        db=db,
        current_user=current_user,
        pod_id=pod_id,
        approval_role=approval_role,
        roster_run_id=roster_run_id,
    )


@router.post(
    "/runs/{roster_run_id}/approvals/submit",
    response_model=RosterApprovalSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit an eligible STRICT roster run for pod and manager approval",
)
def submit_roster_approval(
    roster_run_id: int,
    payload: Optional[RosterSubmitApprovalRequest] = None,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db),
):
    """Validate roster eligibility and open approval review slots atomically."""
    req = payload or RosterSubmitApprovalRequest()
    try:
        return submit_roster_for_approval(
            db=db,
            roster_run_id=roster_run_id,
            request=req,
            current_user=current_user,
        )
    except RosterApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ROSTER_RUN_NOT_FOUND", "message": str(exc)},
        ) from exc
    except RosterApprovalConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message, "roster_run_id": exc.roster_run_id},
        ) from exc
    except RosterApprovalValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": exc.code,
                "message": exc.message,
                "roster_run_id": exc.roster_run_id,
                "blockers": exc.blockers,
            },
        ) from exc


@router.get(
    "/runs/{roster_run_id}/approvals",
    response_model=RosterApprovalSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Inspect approval status, publishability readiness, and full roster details",
)
def get_run_approval_details(
    roster_run_id: int,
    include_detail: bool = Query(default=True),
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Return active approval state, blockers, and complete roster details prior to sign-off."""
    _ = current_user
    try:
        return get_roster_approval_summary(
            db=db,
            roster_run_id=roster_run_id,
            include_roster_detail=include_detail,
        )
    except RosterApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ROSTER_RUN_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.get(
    "/runs/{roster_run_id}/approvals/history",
    response_model=RosterApprovalHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve full approval and publishing audit history for a roster run",
)
def get_run_approval_history_endpoint(
    roster_run_id: int,
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Return all chronological approval rounds and APPROVAL/PUBLISH audit log entries."""
    _ = current_user
    try:
        return get_roster_approval_history(db=db, roster_run_id=roster_run_id)
    except RosterApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ROSTER_RUN_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.post(
    "/runs/{roster_run_id}/approvals/approve",
    response_model=RosterApprovalSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve a roster run (POD_LEAD per assigned pod, OPERATIONS_MANAGER final, or ADMIN oversight)",
)
def approve_roster_endpoint(
    roster_run_id: int,
    payload: Optional[RosterApproveRequest] = None,
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Record an authorized pod-level or final approval atomically with audit trail."""
    req = payload or RosterApproveRequest()
    try:
        return approve_roster_run(
            db=db,
            roster_run_id=roster_run_id,
            request=req,
            current_user=current_user,
        )
    except RosterApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ROSTER_APPROVAL_NOT_FOUND", "message": str(exc)},
        ) from exc
    except RosterApprovalForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except RosterApprovalConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message, "roster_run_id": exc.roster_run_id},
        ) from exc
    except RosterApprovalValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": exc.code,
                "message": exc.message,
                "roster_run_id": exc.roster_run_id,
                "blockers": exc.blockers,
            },
        ) from exc


@router.post(
    "/runs/{roster_run_id}/approvals/reject",
    response_model=RosterApprovalSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject a submitted roster run with a mandatory reason",
)
def reject_roster_endpoint(
    roster_run_id: int,
    payload: RosterRejectRequest,
    current_user: AppUser = Depends(require_read_access),
    db: Session = Depends(get_db),
):
    """Reject the active approval round with a mandatory reason and preserve audit history."""
    try:
        return reject_roster_run(
            db=db,
            roster_run_id=roster_run_id,
            request=payload,
            current_user=current_user,
        )
    except RosterApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ROSTER_APPROVAL_NOT_FOUND", "message": str(exc)},
        ) from exc
    except RosterApprovalForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except RosterApprovalConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message, "roster_run_id": exc.roster_run_id},
        ) from exc
    except RosterApprovalValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": exc.code,
                "message": exc.message,
                "roster_run_id": exc.roster_run_id,
                "blockers": exc.blockers,
            },
        ) from exc


@router.post(
    "/runs/{roster_run_id}/publish",
    response_model=RosterPublishResponse,
    status_code=status.HTTP_200_OK,
    summary="Independently validate, supersede prior published roster, and publish atomically",
)
def publish_roster_endpoint(
    roster_run_id: int,
    payload: Optional[RosterPublishRequest] = None,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db),
):
    """Publish a fully approved STRICT roster run and supersede any prior published run for the same period."""
    req = payload or RosterPublishRequest()
    try:
        return publish_roster_run(
            db=db,
            roster_run_id=roster_run_id,
            request=req,
            current_user=current_user,
        )
    except RosterApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ROSTER_RUN_NOT_FOUND", "message": str(exc)},
        ) from exc
    except RosterApprovalConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message, "roster_run_id": exc.roster_run_id},
        ) from exc
    except RosterApprovalValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": exc.code,
                "message": exc.message,
                "roster_run_id": exc.roster_run_id,
                "blockers": exc.blockers,
            },
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected failure during /api/v1/rosters/runs/%s/publish", roster_run_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "ROSTER_PUBLISH_INTERNAL_ERROR",
                "message": "Unexpected error occurred while publishing roster run.",
            },
        ) from exc





