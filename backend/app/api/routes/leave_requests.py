from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, aliased
from typing import List, Optional
from datetime import date, datetime, timezone

from app.db.session import get_db
from app.models.scheduling import LeaveRequest
from app.models.master import Employee
from app.models.auth import AppUser
from app.schemas.scheduling_schemas import (
    LeaveRequestCreate,
    LeaveRequestUpdate,
    LeaveRequestApproval,
    LeaveRequestResponse
)
from app.core.dependencies import require_read_access, require_write_access, get_current_user
from app.core.id_generator import generate_sequential_id, LOCK_KEY_LEAVE_REQUEST
from app.core.scheduling_utils import resolve_approver_name

router = APIRouter(prefix="/leave-requests", tags=["Leave Management"])


@router.get("", response_model=List[LeaveRequestResponse], dependencies=[Depends(require_read_access)])
def get_leave_requests(
    employee_id: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    leave_type: Optional[str] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db)
):
    Emp = aliased(Employee, name="emp")
    ApproverEmp = aliased(Employee, name="approver_emp")
    ApproverUser = aliased(AppUser, name="approver_user")

    query = (
        db.query(LeaveRequest, Emp.full_name, ApproverEmp.full_name, ApproverUser.username, ApproverUser.role)
        .join(Emp, LeaveRequest.employee_id == Emp.employee_id)
        .outerjoin(ApproverEmp, LeaveRequest.approved_by == ApproverEmp.employee_id)
        .outerjoin(ApproverUser, LeaveRequest.approved_by_user_id == ApproverUser.user_id)
    )

    if employee_id:
        query = query.filter(LeaveRequest.employee_id == employee_id)
    if status_filter:
        query = query.filter(LeaveRequest.status == status_filter)
    if leave_type:
        query = query.filter(LeaveRequest.leave_type == leave_type)
    if start_date:
        query = query.filter(LeaveRequest.end_date >= start_date)
    if end_date:
        query = query.filter(LeaveRequest.start_date <= end_date)

    results = query.order_by(LeaveRequest.requested_at.desc(), LeaveRequest.start_date.desc()).all()

    response = []
    for lr, emp_name, app_emp_name, user_name, user_role in results:
        data = LeaveRequestResponse.model_validate(lr)
        data.employee_name = emp_name
        data.approver_username = user_name
        data.approver_role = user_role

        if app_emp_name and app_emp_name.strip():
            data.approver_name = app_emp_name.strip()
        elif user_name:
            data.approver_name = user_name
        elif lr.approver_snapshot:
            data.approver_name = lr.approver_snapshot
        else:
            data.approver_name = resolve_approver_name(None, lr.reason)

        response.append(data)
    return response


@router.get("/{leave_request_id}", response_model=LeaveRequestResponse, dependencies=[Depends(require_read_access)])
def get_leave_request(leave_request_id: str, db: Session = Depends(get_db)):
    Emp = aliased(Employee, name="emp")
    ApproverEmp = aliased(Employee, name="approver_emp")
    ApproverUser = aliased(AppUser, name="approver_user")

    result = (
        db.query(LeaveRequest, Emp.full_name, ApproverEmp.full_name, ApproverUser.username, ApproverUser.role)
        .join(Emp, LeaveRequest.employee_id == Emp.employee_id)
        .outerjoin(ApproverEmp, LeaveRequest.approved_by == ApproverEmp.employee_id)
        .outerjoin(ApproverUser, LeaveRequest.approved_by_user_id == ApproverUser.user_id)
        .filter(LeaveRequest.leave_request_id == leave_request_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Leave request {leave_request_id} not found")

    lr, emp_name, app_emp_name, user_name, user_role = result
    data = LeaveRequestResponse.model_validate(lr)
    data.employee_name = emp_name
    data.approver_username = user_name
    data.approver_role = user_role

    if app_emp_name and app_emp_name.strip():
        data.approver_name = app_emp_name.strip()
    elif user_name:
        data.approver_name = user_name
    elif lr.approver_snapshot:
        data.approver_name = lr.approver_snapshot
    else:
        data.approver_name = resolve_approver_name(None, lr.reason)

    return data


@router.post("", response_model=LeaveRequestResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_leave_request(payload: LeaveRequestCreate, db: Session = Depends(get_db)):
    if not db.query(Employee).filter(Employee.employee_id == payload.employee_id).first():
        raise HTTPException(status_code=400, detail=f"Employee {payload.employee_id} does not exist")

    # Overlap check with active leave
    overlap = db.query(LeaveRequest).filter(
        LeaveRequest.employee_id == payload.employee_id,
        LeaveRequest.status.in_(["PENDING", "APPROVED"]),
        LeaveRequest.start_date <= payload.end_date,
        LeaveRequest.end_date >= payload.start_date
    ).first()
    if overlap:
        raise HTTPException(
            status_code=400,
            detail=f"Employee already has a {overlap.status} leave request ({overlap.leave_request_id}) from {overlap.start_date} to {overlap.end_date}."
        )

    leave_id = generate_sequential_id(
        db, "leave_requests", "leave_request_id", "LR", 3, LOCK_KEY_LEAVE_REQUEST
    )

    new_lr = LeaveRequest(
        leave_request_id=leave_id,
        employee_id=payload.employee_id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        leave_type=payload.leave_type,
        status="PENDING",
        reason=payload.reason,
        requested_at=date.today(),
        approved_by=None
    )
    db.add(new_lr)
    db.commit()
    db.refresh(new_lr)
    return get_leave_request(new_lr.leave_request_id, db)


@router.put("/{leave_request_id}", response_model=LeaveRequestResponse, dependencies=[Depends(require_write_access)])
def update_leave_request(leave_request_id: str, payload: LeaveRequestUpdate, db: Session = Depends(get_db)):
    lr = db.query(LeaveRequest).filter(LeaveRequest.leave_request_id == leave_request_id).first()
    if not lr:
        raise HTTPException(status_code=404, detail=f"Leave request {leave_request_id} not found")

    if lr.status != "PENDING":
        raise HTTPException(status_code=400, detail=f"Cannot edit leave request in {lr.status} status. Only PENDING requests can be modified.")

    new_start = payload.start_date or lr.start_date
    new_end = payload.end_date or lr.end_date
    if new_end < new_start:
        raise HTTPException(status_code=400, detail="end_date must be greater than or equal to start_date")

    # Overlap check excluding self
    overlap = db.query(LeaveRequest).filter(
        LeaveRequest.employee_id == lr.employee_id,
        LeaveRequest.leave_request_id != leave_request_id,
        LeaveRequest.status.in_(["PENDING", "APPROVED"]),
        LeaveRequest.start_date <= new_end,
        LeaveRequest.end_date >= new_start
    ).first()
    if overlap:
        raise HTTPException(
            status_code=400,
            detail=f"Updated dates overlap with existing {overlap.status} leave ({overlap.leave_request_id})."
        )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(lr, field, value)

    db.commit()
    db.refresh(lr)
    return get_leave_request(leave_request_id, db)


@router.post("/{leave_request_id}/approve", response_model=LeaveRequestResponse)
def approve_leave_request(
    leave_request_id: str,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db)
):
    """
    Approve a pending leave request.
    Records authenticated application user ID, snapshot, decision timestamp, and employee_id if linked.
    """
    lr = db.query(LeaveRequest).filter(LeaveRequest.leave_request_id == leave_request_id).first()
    if not lr:
        raise HTTPException(status_code=404, detail=f"Leave request {leave_request_id} not found")

    if lr.status != "PENDING":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot approve leave request {leave_request_id} in {lr.status} status. Only PENDING requests can be approved."
        )

    now = datetime.now(timezone.utc)
    snapshot = f"{current_user.username} ({current_user.role})"

    lr.status = "APPROVED"
    lr.approved_by_user_id = current_user.user_id
    lr.approved_by = current_user.employee_id  # Links if associated; None if unlinked
    lr.decided_at = now
    lr.approver_snapshot = snapshot

    manager_tag = f"[Approved by: {snapshot}]"
    if not lr.reason:
        lr.reason = manager_tag
    elif manager_tag not in lr.reason:
        lr.reason = f"{lr.reason} {manager_tag}".strip()

    db.commit()
    db.refresh(lr)
    return get_leave_request(leave_request_id, db)


@router.post("/{leave_request_id}/reject", response_model=LeaveRequestResponse)
def reject_leave_request(
    leave_request_id: str,
    payload: Optional[LeaveRequestApproval] = None,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db)
):
    """
    Reject a pending leave request.
    Records authenticated application user ID, snapshot, decision timestamp, and rejection reason.
    """
    lr = db.query(LeaveRequest).filter(LeaveRequest.leave_request_id == leave_request_id).first()
    if not lr:
        raise HTTPException(status_code=404, detail=f"Leave request {leave_request_id} not found")

    if lr.status != "PENDING":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot reject leave request {leave_request_id} in {lr.status} status. Only PENDING requests can be rejected."
        )

    now = datetime.now(timezone.utc)
    snapshot = f"{current_user.username} ({current_user.role})"

    lr.status = "REJECTED"
    lr.approved_by_user_id = current_user.user_id
    lr.approved_by = current_user.employee_id
    lr.decided_at = now
    lr.approver_snapshot = snapshot

    rej_note = f" - {payload.reason}" if (payload and payload.reason) else ""
    manager_tag = f"[Rejected by: {snapshot}{rej_note}]"
    if not lr.reason:
        lr.reason = manager_tag
    elif manager_tag not in lr.reason:
        lr.reason = f"{lr.reason} {manager_tag}".strip()

    db.commit()
    db.refresh(lr)
    return get_leave_request(leave_request_id, db)


@router.delete("/{leave_request_id}", dependencies=[Depends(require_write_access)])
def delete_leave_request(leave_request_id: str, db: Session = Depends(get_db)):
    lr = db.query(LeaveRequest).filter(LeaveRequest.leave_request_id == leave_request_id).first()
    if not lr:
        raise HTTPException(status_code=404, detail=f"Leave request {leave_request_id} not found")
    db.delete(lr)
    db.commit()
    return {"message": f"Leave request {leave_request_id} deleted successfully"}

