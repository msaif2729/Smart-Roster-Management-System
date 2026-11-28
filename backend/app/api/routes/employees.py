from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from typing import Optional, List
from app.db.session import get_db
from app.models.master import Employee, Pod, EmployeeQualification, EmployeeAssignment, Process, Brand
from app.core.id_generator import generate_sequential_id, LOCK_KEY_EMPLOYEE
from app.core.dependencies import require_write_access, require_read_access
from app.schemas.master_schemas import (
    EmployeeCreate,
    EmployeeUpdate,
    EmployeeResponse,
    EmployeeDetailResponse,
    EmployeeListResponse,
    QualificationBrief,
    AssignmentBrief,
)

router = APIRouter(prefix="/employees", tags=["Employees"])


@router.get("", response_model=EmployeeListResponse, dependencies=[Depends(require_read_access)])
def get_employees(
    search: Optional[str] = Query(None, description="Search by name, email, or employee code"),
    pod_id: Optional[str] = Query(None, description="Filter by pod ID"),
    status: Optional[str] = Query(None, description="Filter by employment status (ACTIVE, INACTIVE, ON_NOTICE)"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = db.query(Employee)

    if pod_id:
        query = query.filter(Employee.pod_id == pod_id)

    if status:
        query = query.filter(Employee.employment_status == status)

    if search:
        search_fmt = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(Employee.first_name).like(search_fmt),
                func.lower(Employee.last_name).like(search_fmt),
                func.lower(Employee.email).like(search_fmt),
                func.lower(Employee.employee_code).like(search_fmt),
            )
        )

    total = query.count()
    employees = query.order_by(Employee.employee_code).offset(skip).limit(limit).all()

    items = []
    for emp in employees:
        resp = EmployeeResponse.model_validate(emp)
        if emp.pod:
            resp.pod_name = emp.pod.pod_name
        items.append(resp)

    return EmployeeListResponse(total=total, items=items)


@router.get("/{employee_id}", response_model=EmployeeDetailResponse, dependencies=[Depends(require_read_access)])
def get_employee_detail(employee_id: str, db: Session = Depends(get_db)):
    emp = db.query(Employee).filter(Employee.employee_id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    resp = EmployeeDetailResponse.model_validate(emp)
    if emp.pod:
        resp.pod_name = emp.pod.pod_name

    # Load qualifications
    quals = (
        db.query(EmployeeQualification, Process)
        .join(Process, Process.process_id == EmployeeQualification.process_id)
        .filter(EmployeeQualification.employee_id == employee_id)
        .all()
    )
    resp.qualifications = [
        QualificationBrief(
            qualification_id=q.qualification_id,
            process_id=q.process_id,
            process_code=p.process_code,
            process_name=p.process_name,
            proficiency_level=q.proficiency_level,
            is_active=q.is_active,
            certified_on=q.certified_on,
        )
        for q, p in quals
    ]

    # Load assignments
    asgs = (
        db.query(EmployeeAssignment, Brand, Process)
        .join(Brand, Brand.brand_id == EmployeeAssignment.brand_id)
        .join(Process, Process.process_id == EmployeeAssignment.process_id)
        .filter(EmployeeAssignment.employee_id == employee_id)
        .order_by(EmployeeAssignment.priority)
        .all()
    )
    resp.assignments = [
        AssignmentBrief(
            assignment_id=a.assignment_id,
            brand_id=a.brand_id,
            brand_name=b.brand_name,
            process_id=a.process_id,
            process_code=p.process_code,
            assignment_type=a.assignment_type,
            priority=a.priority,
            valid_from=a.valid_from,
            valid_to=a.valid_to,
            is_active=a.is_active,
            notes=a.notes,
        )
        for a, b, p in asgs
    ]

    return resp


@router.post("", response_model=EmployeeResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_employee(payload: EmployeeCreate, db: Session = Depends(get_db)):
    # Validate unique employee_code
    if db.query(Employee).filter(Employee.employee_code == payload.employee_code).first():
        raise HTTPException(status_code=400, detail="Employee code already in use")

    # Validate unique email
    if db.query(Employee).filter(Employee.email == payload.email).first():
        raise HTTPException(status_code=400, detail="Employee email already in use")

    # Validate pod if supplied
    if payload.pod_id and not db.query(Pod).filter(Pod.pod_id == payload.pod_id).first():
        raise HTTPException(status_code=400, detail="Specified Pod ID does not exist")

    # Concurrency-safe sequential ID generation
    new_id = generate_sequential_id(
        db=db,
        table_name="employees",
        id_column_name="employee_id",
        prefix="E",
        pad_length=3,
        lock_key=LOCK_KEY_EMPLOYEE
    )

    emp = Employee(
        employee_id=new_id,
        employee_code=payload.employee_code,
        first_name=payload.first_name,
        last_name=payload.last_name,
        email=payload.email,
        pod_id=payload.pod_id,
        employment_status=payload.employment_status,
        employment_type=payload.employment_type,
        daily_capacity_hours=payload.daily_capacity_hours,
        weekly_capacity_hours=payload.weekly_capacity_hours,
        hire_date=payload.hire_date,
        notes=payload.notes,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)

    resp = EmployeeResponse.model_validate(emp)
    if emp.pod:
        resp.pod_name = emp.pod.pod_name
    return resp


@router.put("/{employee_id}", response_model=EmployeeResponse, dependencies=[Depends(require_write_access)])
def update_employee(employee_id: str, payload: EmployeeUpdate, db: Session = Depends(get_db)):
    emp = db.query(Employee).filter(Employee.employee_id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    update_data = payload.model_dump(exclude_unset=True)

    if "employee_code" in update_data and update_data["employee_code"] != emp.employee_code:
        if db.query(Employee).filter(Employee.employee_code == update_data["employee_code"]).first():
            raise HTTPException(status_code=400, detail="Employee code already in use")

    if "email" in update_data and update_data["email"] != emp.email:
        if db.query(Employee).filter(Employee.email == update_data["email"]).first():
            raise HTTPException(status_code=400, detail="Email already in use")

    if "pod_id" in update_data and update_data["pod_id"] and update_data["pod_id"] != emp.pod_id:
        if not db.query(Pod).filter(Pod.pod_id == update_data["pod_id"]).first():
            raise HTTPException(status_code=400, detail="Specified Pod ID does not exist")

    for key, value in update_data.items():
        setattr(emp, key, value)

    db.commit()
    db.refresh(emp)

    resp = EmployeeResponse.model_validate(emp)
    if emp.pod:
        resp.pod_name = emp.pod.pod_name
    return resp


@router.patch("/{employee_id}/status", response_model=EmployeeResponse, dependencies=[Depends(require_write_access)])
def update_employee_status(
    employee_id: str,
    status_val: str = Query(..., regex="^(ACTIVE|INACTIVE|ON_NOTICE)$"),
    db: Session = Depends(get_db)
):
    emp = db.query(Employee).filter(Employee.employee_id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    emp.employment_status = status_val
    db.commit()
    db.refresh(emp)

    resp = EmployeeResponse.model_validate(emp)
    if emp.pod:
        resp.pod_name = emp.pod.pod_name
    return resp


@router.delete("/{employee_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(require_write_access)])
def delete_employee(
    employee_id: str,
    force: bool = Query(False, description="If True, removes qualifications/assignments and deactivates"),
    db: Session = Depends(get_db)
):
    """
    Deactivate or remove employee. Prevents accidental deletion if leading a pod or actively assigned.
    """
    emp = db.query(Employee).filter(Employee.employee_id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    # Check if leading any pod
    led_pod = db.query(Pod).filter(Pod.lead_employee_id == employee_id).first()
    if led_pod:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete employee: Currently assigned as Pod Lead for '{led_pod.pod_name}'. Reassign pod lead first."
        )

    # Check active assignments
    active_asgs = db.query(EmployeeAssignment).filter(EmployeeAssignment.employee_id == employee_id, EmployeeAssignment.is_active == True).count()
    if active_asgs > 0 and not force:
        # Soft deactivate instead of hard delete
        emp.employment_status = "INACTIVE"
        db.commit()
        return {"action": "deactivated", "employee_id": employee_id, "message": "Employee deactivated due to existing assignments."}

    # If force or no active assignments, delete safely
    db.delete(emp)
    db.commit()
    return {"action": "deleted", "employee_id": employee_id, "message": "Employee permanently removed."}
