from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import date

from app.db.session import get_db
from app.models.scheduling import EmployeeAvailability
from app.models.master import Employee
from app.schemas.scheduling_schemas import (
    EmployeeAvailabilityCreate,
    EmployeeAvailabilityUpdate,
    EmployeeAvailabilityResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_AVAILABILITY

router = APIRouter(prefix="/availability", tags=["Employee Availability"])


@router.get("", response_model=List[EmployeeAvailabilityResponse], dependencies=[Depends(require_read_access)])
def get_availabilities(
    employee_id: Optional[str] = Query(None),
    availability_status: Optional[str] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    source: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    query = (
        db.query(EmployeeAvailability, Employee.full_name)
        .join(Employee, EmployeeAvailability.employee_id == Employee.employee_id)
    )

    if employee_id:
        query = query.filter(EmployeeAvailability.employee_id == employee_id)
    if availability_status:
        query = query.filter(EmployeeAvailability.availability_status == availability_status)
    if source:
        query = query.filter(EmployeeAvailability.source == source)
    if start_date:
        query = query.filter(EmployeeAvailability.availability_date >= start_date)
    if end_date:
        query = query.filter(EmployeeAvailability.availability_date <= end_date)

    results = query.order_by(EmployeeAvailability.availability_date.desc()).all()

    response = []
    for av, emp_name in results:
        data = EmployeeAvailabilityResponse.model_validate(av)
        data.employee_name = emp_name
        response.append(data)
    return response


@router.get("/{availability_id}", response_model=EmployeeAvailabilityResponse, dependencies=[Depends(require_read_access)])
def get_availability(availability_id: str, db: Session = Depends(get_db)):
    result = (
        db.query(EmployeeAvailability, Employee.full_name)
        .join(Employee, EmployeeAvailability.employee_id == Employee.employee_id)
        .filter(EmployeeAvailability.availability_id == availability_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Availability record {availability_id} not found")

    av, emp_name = result
    data = EmployeeAvailabilityResponse.model_validate(av)
    data.employee_name = emp_name
    return data


@router.post("", response_model=EmployeeAvailabilityResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_availability(payload: EmployeeAvailabilityCreate, db: Session = Depends(get_db)):
    if not db.query(Employee).filter(Employee.employee_id == payload.employee_id).first():
        raise HTTPException(status_code=400, detail=f"Employee {payload.employee_id} does not exist")

    # Unique constraint (employee_id, availability_date)
    existing = db.query(EmployeeAvailability).filter(
        EmployeeAvailability.employee_id == payload.employee_id,
        EmployeeAvailability.availability_date == payload.availability_date
    ).first()
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"An availability record ({existing.availability_id}) already exists for employee {payload.employee_id} on {payload.availability_date} with status {existing.availability_status}."
        )

    avail_id = generate_sequential_id(
        db, "employee_availability", "availability_id", "AV", 3, LOCK_KEY_AVAILABILITY
    )

    new_av = EmployeeAvailability(
        availability_id=avail_id,
        employee_id=payload.employee_id,
        availability_date=payload.availability_date,
        availability_status=payload.availability_status,
        reason=payload.reason,
        source=payload.source
    )
    db.add(new_av)
    db.commit()
    db.refresh(new_av)
    return get_availability(new_av.availability_id, db)


@router.put("/{availability_id}", response_model=EmployeeAvailabilityResponse, dependencies=[Depends(require_write_access)])
def update_availability(availability_id: str, payload: EmployeeAvailabilityUpdate, db: Session = Depends(get_db)):
    av = db.query(EmployeeAvailability).filter(EmployeeAvailability.availability_id == availability_id).first()
    if not av:
        raise HTTPException(status_code=404, detail=f"Availability record {availability_id} not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(av, field, value)

    db.commit()
    db.refresh(av)
    return get_availability(availability_id, db)


@router.delete("/{availability_id}", dependencies=[Depends(require_write_access)])
def delete_availability(availability_id: str, db: Session = Depends(get_db)):
    av = db.query(EmployeeAvailability).filter(EmployeeAvailability.availability_id == availability_id).first()
    if not av:
        raise HTTPException(status_code=404, detail=f"Availability record {availability_id} not found")
    db.delete(av)
    db.commit()
    return {"message": f"Availability record {availability_id} deleted successfully"}

