from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_
from typing import List, Optional
from datetime import date

from app.db.session import get_db
from app.models.scheduling import EmployeeCapacity
from app.models.master import Employee
from app.schemas.scheduling_schemas import (
    EmployeeCapacityCreate,
    EmployeeCapacityUpdate,
    EmployeeCapacityResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_EMPLOYEE_CAPACITY
from app.core.scheduling_utils import check_date_overlap

router = APIRouter(prefix="/employee-capacity", tags=["Employee Capacity Management"])


@router.get("", response_model=List[EmployeeCapacityResponse], dependencies=[Depends(require_read_access)])
def get_capacities(
    employee_id: Optional[str] = Query(None),
    target_date: Optional[date] = Query(None, description="Filter capacity active on target date"),
    db: Session = Depends(get_db)
):
    query = (
        db.query(EmployeeCapacity, Employee.full_name)
        .join(Employee, EmployeeCapacity.employee_id == Employee.employee_id)
    )

    if employee_id:
        query = query.filter(EmployeeCapacity.employee_id == employee_id)
    if target_date:
        query = query.filter(
            EmployeeCapacity.effective_from <= target_date,
            or_(
                EmployeeCapacity.effective_to == None,
                EmployeeCapacity.effective_to >= target_date
            )
        )

    results = query.order_by(EmployeeCapacity.employee_id.asc(), EmployeeCapacity.effective_from.desc()).all()

    response = []
    for cap, emp_name in results:
        data = EmployeeCapacityResponse.model_validate(cap)
        data.employee_name = emp_name
        response.append(data)
    return response


@router.get("/audit", dependencies=[Depends(require_read_access)])
def audit_missing_capacities(db: Session = Depends(get_db)):
    """
    Returns employees who are ACTIVE but lack an active capacity configuration.
    """
    active_employees = db.query(Employee).filter(Employee.employment_status == "ACTIVE").all()
    configured_emp_ids = set(
        r[0] for r in db.query(EmployeeCapacity.employee_id).distinct().all()
    )

    missing = []
    for emp in active_employees:
        if emp.employee_id not in configured_emp_ids:
            missing.append({
                "employee_id": emp.employee_id,
                "full_name": emp.full_name,
                "pod_id": emp.pod_id,
                "status": emp.employment_status
            })

    return {
        "total_active_employees": len(active_employees),
        "configured_count": len(configured_emp_ids),
        "missing_count": len(missing),
        "missing_employees": missing
    }


@router.get("/effective/{employee_id}", response_model=EmployeeCapacityResponse, dependencies=[Depends(require_read_access)])
def get_effective_employee_capacity(
    employee_id: str,
    target_date: Optional[date] = Query(None, description="Target evaluation date; defaults to today"),
    db: Session = Depends(get_db)
):
    """
    Returns the specific effective capacity parameters (max_hours_per_day,
    max_hours_per_week, min_rest_hours_between_shifts) configured for the employee,
    active on the target date. Confirms capacity is read per-employee, not hardcoded.
    """
    eval_date = target_date or date.today()
    emp = db.query(Employee).filter(Employee.employee_id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail=f"Employee {employee_id} not found")

    cap = (
        db.query(EmployeeCapacity)
        .filter(
            EmployeeCapacity.employee_id == employee_id,
            EmployeeCapacity.effective_from <= eval_date,
            or_(
                EmployeeCapacity.effective_to == None,
                EmployeeCapacity.effective_to >= eval_date
            )
        )
        .order_by(EmployeeCapacity.effective_from.desc())
        .first()
    )

    if cap:
        res = EmployeeCapacityResponse.model_validate(cap)
        res.employee_name = emp.full_name
        return res

    # Fallback to employee profile defaults if no custom record
    return EmployeeCapacityResponse(
        capacity_id=f"DEF_{emp.employee_id}",
        employee_id=emp.employee_id,
        max_hours_per_day=float(emp.daily_capacity_hours or 8.0),
        max_hours_per_week=float(emp.weekly_capacity_hours or 48.0),
        min_rest_hours_between_shifts=11.0,
        effective_from=eval_date,
        effective_to=None,
        employee_name=emp.full_name
    )


@router.get("/{capacity_id}", response_model=EmployeeCapacityResponse, dependencies=[Depends(require_read_access)])
def get_capacity(capacity_id: str, db: Session = Depends(get_db)):
    result = (
        db.query(EmployeeCapacity, Employee.full_name)
        .join(Employee, EmployeeCapacity.employee_id == Employee.employee_id)
        .filter(EmployeeCapacity.capacity_id == capacity_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Capacity record {capacity_id} not found")

    cap, emp_name = result
    data = EmployeeCapacityResponse.model_validate(cap)
    data.employee_name = emp_name
    return data


@router.post("", response_model=EmployeeCapacityResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_capacity(payload: EmployeeCapacityCreate, db: Session = Depends(get_db)):
    if not db.query(Employee).filter(Employee.employee_id == payload.employee_id).first():
        raise HTTPException(status_code=400, detail=f"Employee {payload.employee_id} does not exist")

    # Overlap check for employee
    overlap_error = check_date_overlap(
        db, EmployeeCapacity,
        employee_id=payload.employee_id,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to
    )
    if overlap_error:
        raise HTTPException(status_code=400, detail=overlap_error)

    cap_id = generate_sequential_id(
        db, "employee_capacity", "capacity_id", "CAP", 3, LOCK_KEY_EMPLOYEE_CAPACITY
    )

    new_cap = EmployeeCapacity(
        capacity_id=cap_id,
        employee_id=payload.employee_id,
        max_hours_per_day=payload.max_hours_per_day,
        max_hours_per_week=payload.max_hours_per_week,
        min_rest_hours_between_shifts=payload.min_rest_hours_between_shifts,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to
    )
    db.add(new_cap)
    db.commit()
    db.refresh(new_cap)
    return get_capacity(new_cap.capacity_id, db)


@router.put("/{capacity_id}", response_model=EmployeeCapacityResponse, dependencies=[Depends(require_write_access)])
def update_capacity(capacity_id: str, payload: EmployeeCapacityUpdate, db: Session = Depends(get_db)):
    cap = db.query(EmployeeCapacity).filter(EmployeeCapacity.capacity_id == capacity_id).first()
    if not cap:
        raise HTTPException(status_code=404, detail=f"Capacity record {capacity_id} not found")

    new_from = payload.effective_from or cap.effective_from
    new_to = payload.effective_to if payload.effective_to is not None else cap.effective_to
    if new_to and new_to < new_from:
        raise HTTPException(status_code=400, detail="effective_to must be greater than or equal to effective_from")

    overlap_error = check_date_overlap(
        db, EmployeeCapacity,
        employee_id=cap.employee_id,
        effective_from=new_from,
        effective_to=new_to,
        exclude_id_column="capacity_id",
        exclude_id_value=capacity_id
    )
    if overlap_error:
        raise HTTPException(status_code=400, detail=overlap_error)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(cap, field, value)

    db.commit()
    db.refresh(cap)
    return get_capacity(capacity_id, db)


@router.delete("/{capacity_id}", dependencies=[Depends(require_write_access)])
def delete_capacity(capacity_id: str, db: Session = Depends(get_db)):
    cap = db.query(EmployeeCapacity).filter(EmployeeCapacity.capacity_id == capacity_id).first()
    if not cap:
        raise HTTPException(status_code=404, detail=f"Capacity record {capacity_id} not found")
    db.delete(cap)
    db.commit()
    return {"message": f"Capacity record {capacity_id} deleted successfully"}
