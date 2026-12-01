from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from typing import List, Optional

from app.db.session import get_db
from app.models.scheduling import EmployeePreference, Shift
from app.models.master import Employee
from app.schemas.scheduling_schemas import (
    EmployeePreferenceCreate,
    EmployeePreferenceUpdate,
    EmployeePreferenceResponse,
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_EMPLOYEE_PREFERENCE

router = APIRouter(prefix="/employee-preferences", tags=["Employee Preferences"])


@router.get("", response_model=List[EmployeePreferenceResponse], dependencies=[Depends(require_read_access)])
def get_preferences(
    employee_id: Optional[str] = Query(None),
    weekday: Optional[int] = Query(None, ge=0, le=6),
    preference_type: Optional[str] = Query(None),
    preference_group_id: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
):
    query = (
        db.query(EmployeePreference, Employee.full_name, Shift.shift_name)
        .join(Employee, EmployeePreference.employee_id == Employee.employee_id)
        .outerjoin(Shift, EmployeePreference.preferred_shift_id == Shift.shift_id)
    )

    if employee_id:
        query = query.filter(EmployeePreference.employee_id == employee_id)
    if weekday is not None:
        query = query.filter(EmployeePreference.weekday == weekday)
    if preference_type:
        query = query.filter(EmployeePreference.preference_type == preference_type)
    if preference_group_id is not None:
        query = query.filter(EmployeePreference.preference_group_id == preference_group_id)
    if is_active is not None:
        query = query.filter(EmployeePreference.is_active == is_active)

    results = query.order_by(
        EmployeePreference.employee_id.asc(),
        EmployeePreference.preference_group_id.asc().nullslast(),
        EmployeePreference.preference_rank.asc(),
        EmployeePreference.weight.desc(),
    ).all()

    response = []
    for pref, emp_name, shift_name in results:
        data = EmployeePreferenceResponse.model_validate(pref)
        data.employee_name = emp_name
        data.shift_name = shift_name
        response.append(data)
    return response


@router.get("/{preference_id}", response_model=EmployeePreferenceResponse, dependencies=[Depends(require_read_access)])
def get_preference(preference_id: str, db: Session = Depends(get_db)):
    result = (
        db.query(EmployeePreference, Employee.full_name, Shift.shift_name)
        .join(Employee, EmployeePreference.employee_id == Employee.employee_id)
        .outerjoin(Shift, EmployeePreference.preferred_shift_id == Shift.shift_id)
        .filter(EmployeePreference.preference_id == preference_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Preference {preference_id} not found")

    pref, emp_name, shift_name = result
    data = EmployeePreferenceResponse.model_validate(pref)
    data.employee_name = emp_name
    data.shift_name = shift_name
    return data


@router.post("", response_model=EmployeePreferenceResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_preference(payload: EmployeePreferenceCreate, db: Session = Depends(get_db)):
    if not db.query(Employee).filter(Employee.employee_id == payload.employee_id).first():
        raise HTTPException(status_code=400, detail=f"Employee {payload.employee_id} does not exist")
    if payload.preferred_shift_id:
        if not db.query(Shift).filter(Shift.shift_id == payload.preferred_shift_id).first():
            raise HTTPException(status_code=400, detail=f"Shift {payload.preferred_shift_id} does not exist")

    preference_id = generate_sequential_id(
        db, "employee_preferences", "preference_id", "PRF", 3, LOCK_KEY_EMPLOYEE_PREFERENCE
    )

    new_pref = EmployeePreference(
        preference_id=preference_id,
        employee_id=payload.employee_id,
        preference_type=payload.preference_type,
        weekday=payload.weekday,
        specific_date=payload.specific_date,
        preferred_shift_id=payload.preferred_shift_id,
        preference_group_id=payload.preference_group_id,
        preference_rank=payload.preference_rank,
        weight=payload.weight,
        is_active=payload.is_active,
    )
    db.add(new_pref)
    db.commit()
    db.refresh(new_pref)
    return get_preference(new_pref.preference_id, db)


@router.put("/{preference_id}", response_model=EmployeePreferenceResponse, dependencies=[Depends(require_write_access)])
def update_preference(preference_id: str, payload: EmployeePreferenceUpdate, db: Session = Depends(get_db)):
    pref = db.query(EmployeePreference).filter(EmployeePreference.preference_id == preference_id).first()
    if not pref:
        raise HTTPException(status_code=404, detail=f"Preference {preference_id} not found")

    update_data = payload.model_dump(exclude_unset=True)
    if "preferred_shift_id" in update_data and update_data["preferred_shift_id"]:
        if not db.query(Shift).filter(Shift.shift_id == update_data["preferred_shift_id"]).first():
            raise HTTPException(status_code=400, detail=f"Shift {update_data['preferred_shift_id']} does not exist")

    for field, value in update_data.items():
        setattr(pref, field, value)

    if pref.weekday is None and pref.specific_date is None and pref.preferred_shift_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Preference must specify at least one target (weekday, specific_date, or preferred_shift_id)",
        )
    if pref.preference_rank > 1 and not pref.preference_group_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="preference_rank > 1 requires a non-empty preference_group_id",
        )

    db.commit()
    db.refresh(pref)
    return get_preference(preference_id, db)


@router.delete("/{preference_id}", dependencies=[Depends(require_write_access)])
def delete_preference(preference_id: str, db: Session = Depends(get_db)):
    pref = db.query(EmployeePreference).filter(EmployeePreference.preference_id == preference_id).first()
    if not pref:
        raise HTTPException(status_code=404, detail=f"Preference {preference_id} not found")
    db.delete(pref)
    db.commit()
    return {"message": f"Preference {preference_id} deleted successfully"}
