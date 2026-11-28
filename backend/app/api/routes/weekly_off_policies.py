from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload
from typing import List, Optional

from app.db.session import get_db
from app.models.scheduling import WeeklyOffPolicy, WeeklyOffPolicyDay
from app.models.master import Employee
from app.schemas.scheduling_schemas import (
    WeeklyOffPolicyCreate,
    WeeklyOffPolicyUpdate,
    WeeklyOffPolicyResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_WEEKLY_OFF_POLICY

router = APIRouter(prefix="/weekly-off-policies", tags=["Weekly-Off Policies"])


@router.get("", response_model=List[WeeklyOffPolicyResponse], dependencies=[Depends(require_read_access)])
def get_weekly_off_policies(
    employee_id: Optional[str] = Query(None),
    policy_type: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    db: Session = Depends(get_db)
):
    query = (
        db.query(WeeklyOffPolicy, Employee.full_name)
        .join(Employee, WeeklyOffPolicy.employee_id == Employee.employee_id)
        .options(joinedload(WeeklyOffPolicy.days))
    )

    if employee_id:
        query = query.filter(WeeklyOffPolicy.employee_id == employee_id)
    if policy_type:
        query = query.filter(WeeklyOffPolicy.policy_type == policy_type)
    if is_active is not None:
        query = query.filter(WeeklyOffPolicy.is_active == is_active)

    results = query.order_by(WeeklyOffPolicy.employee_id.asc()).all()

    response = []
    for policy, emp_name in results:
        data = WeeklyOffPolicyResponse.model_validate(policy)
        data.employee_name = emp_name
        data.fixed_weekdays = [d.weekday for d in policy.days] if policy.days else []
        response.append(data)
    return response


@router.get("/{policy_id}", response_model=WeeklyOffPolicyResponse, dependencies=[Depends(require_read_access)])
def get_weekly_off_policy(policy_id: str, db: Session = Depends(get_db)):
    result = (
        db.query(WeeklyOffPolicy, Employee.full_name)
        .join(Employee, WeeklyOffPolicy.employee_id == Employee.employee_id)
        .options(joinedload(WeeklyOffPolicy.days))
        .filter(WeeklyOffPolicy.weekly_off_policy_id == policy_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Weekly-off policy {policy_id} not found")

    policy, emp_name = result
    data = WeeklyOffPolicyResponse.model_validate(policy)
    data.employee_name = emp_name
    data.fixed_weekdays = [d.weekday for d in policy.days] if policy.days else []
    return data


@router.post("", response_model=WeeklyOffPolicyResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_weekly_off_policy(payload: WeeklyOffPolicyCreate, db: Session = Depends(get_db)):
    if not db.query(Employee).filter(Employee.employee_id == payload.employee_id).first():
        raise HTTPException(status_code=400, detail=f"Employee {payload.employee_id} does not exist")

    policy_id = generate_sequential_id(
        db, "weekly_off_policies", "weekly_off_policy_id", "WOP", 3, LOCK_KEY_WEEKLY_OFF_POLICY
    )

    new_policy = WeeklyOffPolicy(
        weekly_off_policy_id=policy_id,
        employee_id=payload.employee_id,
        offs_per_week=payload.offs_per_week,
        policy_type=payload.policy_type,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        is_active=payload.is_active
    )
    db.add(new_policy)
    db.flush()

    if payload.policy_type == "FIXED" and payload.fixed_weekdays:
        for wd in payload.fixed_weekdays:
            day_record = WeeklyOffPolicyDay(
                weekly_off_policy_id=policy_id,
                weekday=wd
            )
            db.add(day_record)

    db.commit()
    db.refresh(new_policy)
    return get_weekly_off_policy(new_policy.weekly_off_policy_id, db)


@router.put("/{policy_id}", response_model=WeeklyOffPolicyResponse, dependencies=[Depends(require_write_access)])
def update_weekly_off_policy(policy_id: str, payload: WeeklyOffPolicyUpdate, db: Session = Depends(get_db)):
    policy = db.query(WeeklyOffPolicy).filter(WeeklyOffPolicy.weekly_off_policy_id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=404, detail=f"Weekly-off policy {policy_id} not found")

    if payload.offs_per_week is not None:
        policy.offs_per_week = payload.offs_per_week
    if payload.effective_from is not None:
        policy.effective_from = payload.effective_from
    if payload.effective_to is not None:
        policy.effective_to = payload.effective_to
    if payload.is_active is not None:
        policy.is_active = payload.is_active

    if payload.policy_type is not None:
        policy.policy_type = payload.policy_type

    # Manage fixed_weekdays
    if policy.policy_type == "FLEXIBLE":
        # Clear fixed days
        db.query(WeeklyOffPolicyDay).filter(WeeklyOffPolicyDay.weekly_off_policy_id == policy_id).delete()
    elif policy.policy_type == "FIXED" and payload.fixed_weekdays is not None:
        db.query(WeeklyOffPolicyDay).filter(WeeklyOffPolicyDay.weekly_off_policy_id == policy_id).delete()
        for wd in payload.fixed_weekdays:
            db.add(WeeklyOffPolicyDay(weekly_off_policy_id=policy_id, weekday=wd))

    db.commit()
    db.refresh(policy)
    return get_weekly_off_policy(policy_id, db)


@router.delete("/{policy_id}", dependencies=[Depends(require_write_access)])
def delete_weekly_off_policy(policy_id: str, db: Session = Depends(get_db)):
    policy = db.query(WeeklyOffPolicy).filter(WeeklyOffPolicy.weekly_off_policy_id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=404, detail=f"Weekly-off policy {policy_id} not found")
    db.delete(policy)
    db.commit()
    return {"message": f"Weekly-off policy {policy_id} deleted successfully"}

