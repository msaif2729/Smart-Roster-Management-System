from datetime import date, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload
from typing import List, Optional

from app.db.session import get_db
from app.models.scheduling import SchedulingDefault, WeeklyOffPolicy, WeeklyOffPolicyDay
from app.models.master import Employee
from app.schemas.scheduling_schemas import (
    EffectiveWeeklyOffPolicyResponse,
    SchedulingDefaultsResponse,
    SchedulingDefaultsUpdate,
    WeeklyOffPolicyCreate,
    WeeklyOffPolicyResponse,
    WeeklyOffPolicyUpdate,
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_WEEKLY_OFF_POLICY

router = APIRouter(prefix="/weekly-off-policies", tags=["Weekly-Off Policies"])


def _get_or_init_global_defaults(db: Session) -> SchedulingDefault:
    defaults = db.query(SchedulingDefault).filter(SchedulingDefault.default_id == 1).first()
    if defaults is None:
        defaults = SchedulingDefault(
            default_id=1,
            default_min_offs_per_week=1,
            default_max_offs_per_week=2,
            default_weekly_off_policy_type="FLEXIBLE",
        )
        db.add(defaults)
        db.commit()
        db.refresh(defaults)
    return defaults


def _validate_policy_invariants(
    *,
    policy_type: str,
    offs_per_week: int,
    max_offs_per_week: Optional[int],
    fixed_weekdays: List[int],
    effective_from: date,
    effective_to: Optional[date],
) -> None:
    if effective_to is not None and effective_to < effective_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="effective_to must be greater than or equal to effective_from",
        )
    if max_offs_per_week is not None and max_offs_per_week < offs_per_week:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"max_offs_per_week ({max_offs_per_week}) must be >= offs_per_week ({offs_per_week})",
        )
    if policy_type == "FIXED":
        if not fixed_weekdays:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="FIXED weekly-off policy requires at least one fixed_weekday",
            )
        if len(fixed_weekdays) != offs_per_week:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"FIXED weekly-off policy requires len(fixed_weekdays) ({len(fixed_weekdays)}) "
                    f"to equal offs_per_week ({offs_per_week})"
                ),
            )
    elif policy_type == "FLEXIBLE" and fixed_weekdays:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="FLEXIBLE weekly-off policy cannot define fixed_weekdays",
        )


@router.get(
    "/defaults",
    response_model=SchedulingDefaultsResponse,
    dependencies=[Depends(require_read_access)],
)
def get_global_weekly_off_defaults(db: Session = Depends(get_db)):
    return _get_or_init_global_defaults(db)


@router.put(
    "/defaults",
    response_model=SchedulingDefaultsResponse,
    dependencies=[Depends(require_write_access)],
)
def update_global_weekly_off_defaults(
    payload: SchedulingDefaultsUpdate,
    db: Session = Depends(get_db),
):
    defaults = _get_or_init_global_defaults(db)
    update_data = payload.model_dump(exclude_unset=True)

    new_min = update_data.get("default_min_offs_per_week", defaults.default_min_offs_per_week)
    new_max = update_data.get("default_max_offs_per_week", defaults.default_max_offs_per_week)
    new_type = update_data.get("default_weekly_off_policy_type", defaults.default_weekly_off_policy_type)

    if new_max < new_min:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"default_max_offs_per_week ({new_max}) cannot be less than default_min_offs_per_week ({new_min})",
        )

    defaults.default_min_offs_per_week = new_min
    defaults.default_max_offs_per_week = new_max
    defaults.default_weekly_off_policy_type = new_type
    defaults.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(defaults)
    return defaults


@router.get(
    "/effective",
    response_model=List[EffectiveWeeklyOffPolicyResponse],
    dependencies=[Depends(require_read_access)],
)
def get_effective_weekly_off_policies(
    employee_id: Optional[str] = Query(None),
    as_of_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    target_date = as_of_date or date.today()
    defaults = _get_or_init_global_defaults(db)

    emp_query = db.query(Employee).filter(Employee.employment_status == "ACTIVE")
    if employee_id:
        emp_query = emp_query.filter(Employee.employee_id == employee_id)
    employees = emp_query.order_by(Employee.employee_id.asc()).all()

    if employee_id and not employees:
        raise HTTPException(status_code=404, detail=f"Active employee {employee_id} not found")

    emp_ids = [e.employee_id for e in employees]
    active_policies = (
        db.query(WeeklyOffPolicy)
        .options(joinedload(WeeklyOffPolicy.days))
        .filter(
            WeeklyOffPolicy.employee_id.in_(emp_ids),
            WeeklyOffPolicy.is_active == True,
            WeeklyOffPolicy.effective_from <= target_date,
            or_(
                WeeklyOffPolicy.effective_to.is_(None),
                WeeklyOffPolicy.effective_to >= target_date,
            ),
        )
        .order_by(WeeklyOffPolicy.effective_from.desc(), WeeklyOffPolicy.weekly_off_policy_id.desc())
        .all()
    )

    policy_by_emp = {}
    for pol in active_policies:
        if pol.employee_id not in policy_by_emp:
            policy_by_emp[pol.employee_id] = pol

    resolved: List[EffectiveWeeklyOffPolicyResponse] = []
    for emp in employees:
        pol = policy_by_emp.get(emp.employee_id)
        if pol is not None:
            explicit_max = pol.max_offs_per_week
            if explicit_max is not None:
                eff_max = explicit_max
                inherited_max = False
            elif defaults.default_max_offs_per_week >= pol.offs_per_week:
                eff_max = defaults.default_max_offs_per_week
                inherited_max = True
            else:
                eff_max = None
                inherited_max = False

            resolved.append(
                EffectiveWeeklyOffPolicyResponse(
                    employee_id=emp.employee_id,
                    employee_name=emp.full_name,
                    as_of_date=target_date,
                    source="EMPLOYEE_OVERRIDE",
                    weekly_off_policy_id=pol.weekly_off_policy_id,
                    policy_type=pol.policy_type,
                    min_offs_per_week=pol.offs_per_week,
                    max_offs_per_week=eff_max,
                    explicit_max_offs_per_week=explicit_max,
                    inherited_max_from_global=inherited_max,
                    fixed_weekdays=sorted(d.weekday for d in pol.days) if pol.days else [],
                    effective_from=pol.effective_from,
                    effective_to=pol.effective_to,
                    is_active=pol.is_active,
                )
            )
        else:
            resolved.append(
                EffectiveWeeklyOffPolicyResponse(
                    employee_id=emp.employee_id,
                    employee_name=emp.full_name,
                    as_of_date=target_date,
                    source="GLOBAL_DEFAULT",
                    weekly_off_policy_id=None,
                    policy_type=defaults.default_weekly_off_policy_type,
                    min_offs_per_week=defaults.default_min_offs_per_week,
                    max_offs_per_week=defaults.default_max_offs_per_week,
                    explicit_max_offs_per_week=None,
                    inherited_max_from_global=True,
                    fixed_weekdays=[],
                    effective_from=None,
                    effective_to=None,
                    is_active=True,
                )
            )
    return resolved


@router.get("", response_model=List[WeeklyOffPolicyResponse], dependencies=[Depends(require_read_access)])
def get_weekly_off_policies(
    employee_id: Optional[str] = Query(None),
    policy_type: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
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
        data.fixed_weekdays = sorted(d.weekday for d in policy.days) if policy.days else []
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
    data.fixed_weekdays = sorted(d.weekday for d in policy.days) if policy.days else []
    return data


@router.post("", response_model=WeeklyOffPolicyResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_weekly_off_policy(payload: WeeklyOffPolicyCreate, db: Session = Depends(get_db)):
    if not db.query(Employee).filter(Employee.employee_id == payload.employee_id).first():
        raise HTTPException(status_code=400, detail=f"Employee {payload.employee_id} does not exist")

    fixed_days = sorted(payload.fixed_weekdays or [])
    _validate_policy_invariants(
        policy_type=payload.policy_type,
        offs_per_week=payload.offs_per_week,
        max_offs_per_week=payload.max_offs_per_week,
        fixed_weekdays=fixed_days,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )

    policy_id = generate_sequential_id(
        db, "weekly_off_policies", "weekly_off_policy_id", "WOP", 3, LOCK_KEY_WEEKLY_OFF_POLICY
    )

    new_policy = WeeklyOffPolicy(
        weekly_off_policy_id=policy_id,
        employee_id=payload.employee_id,
        offs_per_week=payload.offs_per_week,
        max_offs_per_week=payload.max_offs_per_week,
        policy_type=payload.policy_type,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        is_active=payload.is_active,
    )
    db.add(new_policy)
    db.flush()

    if payload.policy_type == "FIXED" and fixed_days:
        for wd in fixed_days:
            db.add(WeeklyOffPolicyDay(weekly_off_policy_id=policy_id, weekday=wd))

    db.commit()
    db.refresh(new_policy)
    return get_weekly_off_policy(new_policy.weekly_off_policy_id, db)


@router.put("/{policy_id}", response_model=WeeklyOffPolicyResponse, dependencies=[Depends(require_write_access)])
def update_weekly_off_policy(policy_id: str, payload: WeeklyOffPolicyUpdate, db: Session = Depends(get_db)):
    policy = (
        db.query(WeeklyOffPolicy)
        .options(joinedload(WeeklyOffPolicy.days))
        .filter(WeeklyOffPolicy.weekly_off_policy_id == policy_id)
        .first()
    )
    if not policy:
        raise HTTPException(status_code=404, detail=f"Weekly-off policy {policy_id} not found")

    update_data = payload.model_dump(exclude_unset=True)
    new_offs = update_data.get("offs_per_week", policy.offs_per_week)
    new_max = update_data.get("max_offs_per_week", policy.max_offs_per_week)
    new_type = update_data.get("policy_type", policy.policy_type)
    new_from = update_data.get("effective_from", policy.effective_from)
    new_to = update_data.get("effective_to", policy.effective_to)
    new_active = update_data.get("is_active", policy.is_active)

    if "fixed_weekdays" in update_data:
        new_days = sorted(update_data["fixed_weekdays"] or [])
    elif new_type == "FLEXIBLE":
        new_days = []
    else:
        new_days = sorted(d.weekday for d in policy.days) if policy.days else []

    _validate_policy_invariants(
        policy_type=new_type,
        offs_per_week=new_offs,
        max_offs_per_week=new_max,
        fixed_weekdays=new_days,
        effective_from=new_from,
        effective_to=new_to,
    )

    policy.offs_per_week = new_offs
    policy.max_offs_per_week = new_max
    policy.policy_type = new_type
    policy.effective_from = new_from
    policy.effective_to = new_to
    policy.is_active = new_active

    if new_type == "FLEXIBLE":
        db.query(WeeklyOffPolicyDay).filter(WeeklyOffPolicyDay.weekly_off_policy_id == policy_id).delete()
    elif "fixed_weekdays" in update_data:
        db.query(WeeklyOffPolicyDay).filter(WeeklyOffPolicyDay.weekly_off_policy_id == policy_id).delete()
        for wd in new_days:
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
