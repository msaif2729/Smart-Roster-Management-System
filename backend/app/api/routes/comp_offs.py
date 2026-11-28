from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, aliased
from typing import List, Optional
from datetime import date, datetime, timezone

from app.db.session import get_db
from app.models.scheduling import CompOff
from app.models.master import Employee
from app.models.auth import AppUser
from app.schemas.scheduling_schemas import (
    CompOffCreate,
    CompOffUpdate,
    CompOffApproval,
    CompOffResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_COMP_OFF
from app.core.scheduling_utils import resolve_approver_name

router = APIRouter(prefix="/comp-offs", tags=["Comp-Off Management"])


@router.get("", response_model=List[CompOffResponse], dependencies=[Depends(require_read_access)])
def get_comp_offs(
    employee_id: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db)
):
    Emp = aliased(Employee, name="emp")
    ApproverEmp = aliased(Employee, name="approver_emp")
    ApproverUser = aliased(AppUser, name="approver_user")

    query = (
        db.query(CompOff, Emp.full_name, ApproverEmp.full_name, ApproverUser.username, ApproverUser.role)
        .join(Emp, CompOff.employee_id == Emp.employee_id)
        .outerjoin(ApproverEmp, CompOff.approved_by == ApproverEmp.employee_id)
        .outerjoin(ApproverUser, CompOff.approved_by_user_id == ApproverUser.user_id)
    )

    if employee_id:
        query = query.filter(CompOff.employee_id == employee_id)
    if status_filter:
        query = query.filter(CompOff.status == status_filter)

    results = query.order_by(CompOff.comp_off_date.desc()).all()

    response = []
    for co, emp_name, app_emp_name, user_name, user_role in results:
        data = CompOffResponse.model_validate(co)
        data.employee_name = emp_name
        data.approver_username = user_name
        data.approver_role = user_role

        if app_emp_name and app_emp_name.strip():
            data.approver_name = app_emp_name.strip()
        elif user_name:
            data.approver_name = user_name
        elif co.approver_snapshot:
            data.approver_name = co.approver_snapshot
        else:
            data.approver_name = resolve_approver_name(None, co.reason)

        response.append(data)
    return response


@router.get("/{comp_off_id}", response_model=CompOffResponse, dependencies=[Depends(require_read_access)])
def get_comp_off(comp_off_id: str, db: Session = Depends(get_db)):
    Emp = aliased(Employee, name="emp")
    ApproverEmp = aliased(Employee, name="approver_emp")
    ApproverUser = aliased(AppUser, name="approver_user")

    result = (
        db.query(CompOff, Emp.full_name, ApproverEmp.full_name, ApproverUser.username, ApproverUser.role)
        .join(Emp, CompOff.employee_id == Emp.employee_id)
        .outerjoin(ApproverEmp, CompOff.approved_by == ApproverEmp.employee_id)
        .outerjoin(ApproverUser, CompOff.approved_by_user_id == ApproverUser.user_id)
        .filter(CompOff.comp_off_id == comp_off_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Comp-off {comp_off_id} not found")

    co, emp_name, app_emp_name, user_name, user_role = result
    data = CompOffResponse.model_validate(co)
    data.employee_name = emp_name
    data.approver_username = user_name
    data.approver_role = user_role

    if app_emp_name and app_emp_name.strip():
        data.approver_name = app_emp_name.strip()
    elif user_name:
        data.approver_name = user_name
    elif co.approver_snapshot:
        data.approver_name = co.approver_snapshot
    else:
        data.approver_name = resolve_approver_name(None, co.reason)

    return data


@router.post("", response_model=CompOffResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_comp_off(payload: CompOffCreate, db: Session = Depends(get_db)):
    if not db.query(Employee).filter(Employee.employee_id == payload.employee_id).first():
        raise HTTPException(status_code=400, detail=f"Employee {payload.employee_id} does not exist")

    # Unique (employee_id, comp_off_date)
    existing = db.query(CompOff).filter(
        CompOff.employee_id == payload.employee_id,
        CompOff.comp_off_date == payload.comp_off_date
    ).first()
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"A comp-off record ({existing.comp_off_id}) already exists for employee {payload.employee_id} on {payload.comp_off_date}."
        )

    co_id = generate_sequential_id(
        db, "comp_offs", "comp_off_id", "CO", 3, LOCK_KEY_COMP_OFF
    )

    new_co = CompOff(
        comp_off_id=co_id,
        employee_id=payload.employee_id,
        comp_off_date=payload.comp_off_date,
        earned_date=payload.earned_date,
        status="PENDING",
        approved_by=None,
        reason=payload.reason
    )
    db.add(new_co)
    db.commit()
    db.refresh(new_co)
    return get_comp_off(new_co.comp_off_id, db)


@router.put("/{comp_off_id}", response_model=CompOffResponse, dependencies=[Depends(require_write_access)])
def update_comp_off(comp_off_id: str, payload: CompOffUpdate, db: Session = Depends(get_db)):
    co = db.query(CompOff).filter(CompOff.comp_off_id == comp_off_id).first()
    if not co:
        raise HTTPException(status_code=404, detail=f"Comp-off {comp_off_id} not found")

    if co.status != "PENDING":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot edit comp-off in {co.status} status. Only PENDING requests can be modified."
        )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(co, field, value)

    db.commit()
    db.refresh(co)
    return get_comp_off(comp_off_id, db)


@router.post("/{comp_off_id}/approve", response_model=CompOffResponse)
def approve_comp_off(
    comp_off_id: str,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db)
):
    co = db.query(CompOff).filter(CompOff.comp_off_id == comp_off_id).first()
    if not co:
        raise HTTPException(status_code=404, detail=f"Comp-off {comp_off_id} not found")

    if co.status != "PENDING":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot approve comp-off {comp_off_id} in {co.status} status. Only PENDING requests can be approved."
        )

    now = datetime.now(timezone.utc)
    snapshot = f"{current_user.username} ({current_user.role})"

    co.status = "APPROVED"
    co.approved_by_user_id = current_user.user_id
    co.approved_by = current_user.employee_id
    co.decided_at = now
    co.approver_snapshot = snapshot

    manager_tag = f"[Approved by: {snapshot}]"
    if not co.reason:
        co.reason = manager_tag
    elif manager_tag not in co.reason:
        co.reason = f"{co.reason} {manager_tag}".strip()

    db.commit()
    db.refresh(co)
    return get_comp_off(comp_off_id, db)


@router.post("/{comp_off_id}/reject", response_model=CompOffResponse)
def reject_comp_off(
    comp_off_id: str,
    payload: Optional[CompOffApproval] = None,
    current_user: AppUser = Depends(require_write_access),
    db: Session = Depends(get_db)
):
    co = db.query(CompOff).filter(CompOff.comp_off_id == comp_off_id).first()
    if not co:
        raise HTTPException(status_code=404, detail=f"Comp-off {comp_off_id} not found")

    if co.status != "PENDING":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot reject comp-off {comp_off_id} in {co.status} status. Only PENDING requests can be rejected."
        )

    now = datetime.now(timezone.utc)
    snapshot = f"{current_user.username} ({current_user.role})"

    co.status = "REJECTED"
    co.approved_by_user_id = current_user.user_id
    co.approved_by = current_user.employee_id
    co.decided_at = now
    co.approver_snapshot = snapshot

    rej_note = f" - {payload.reason}" if (payload and payload.reason) else ""
    manager_tag = f"[Rejected by: {snapshot}{rej_note}]"
    if not co.reason:
        co.reason = manager_tag
    elif manager_tag not in co.reason:
        co.reason = f"{co.reason} {manager_tag}".strip()

    db.commit()
    db.refresh(co)
    return get_comp_off(comp_off_id, db)


@router.delete("/{comp_off_id}", dependencies=[Depends(require_write_access)])
def delete_comp_off(comp_off_id: str, db: Session = Depends(get_db)):
    co = db.query(CompOff).filter(CompOff.comp_off_id == comp_off_id).first()
    if not co:
        raise HTTPException(status_code=404, detail=f"Comp-off {comp_off_id} not found")
    db.delete(co)
    db.commit()
    return {"message": f"Comp-off {comp_off_id} deleted successfully"}

