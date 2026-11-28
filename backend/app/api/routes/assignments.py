from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import Optional, List
from app.db.session import get_db
from app.models.master import EmployeeAssignment, EmployeeQualification, Employee, Brand, Process
from app.core.id_generator import generate_sequential_id, LOCK_KEY_ASSIGNMENT, LOCK_KEY_QUALIFICATION
from app.core.dependencies import require_write_access, require_read_access
from app.schemas.master_schemas import (
    AssignmentCreate,
    AssignmentUpdate,
    AssignmentResponse,
    AssignmentListResponse,
    QualificationCreate,
    QualificationUpdate,
    QualificationResponse,
)

router = APIRouter(tags=["Assignments & Qualifications"])


# ==============================================================================
# ASSIGNMENTS
# ==============================================================================

@router.get("/assignments", response_model=AssignmentListResponse, dependencies=[Depends(require_read_access)])
def get_assignments(
    employee_id: Optional[str] = Query(None),
    brand_id: Optional[str] = Query(None),
    process_id: Optional[str] = Query(None),
    assignment_type: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = (
        db.query(EmployeeAssignment, Employee, Brand, Process)
        .join(Employee, Employee.employee_id == EmployeeAssignment.employee_id)
        .join(Brand, Brand.brand_id == EmployeeAssignment.brand_id)
        .join(Process, Process.process_id == EmployeeAssignment.process_id)
    )

    if employee_id:
        query = query.filter(EmployeeAssignment.employee_id == employee_id)
    if brand_id:
        query = query.filter(EmployeeAssignment.brand_id == brand_id)
    if process_id:
        query = query.filter(EmployeeAssignment.process_id == process_id)
    if assignment_type:
        query = query.filter(EmployeeAssignment.assignment_type == assignment_type)
    if is_active is not None:
        query = query.filter(EmployeeAssignment.is_active == is_active)

    total = query.count()
    rows = query.order_by(EmployeeAssignment.assignment_id).offset(skip).limit(limit).all()

    items = []
    for a, emp, b, p in rows:
        items.append(
            AssignmentResponse(
                assignment_id=a.assignment_id,
                employee_id=a.employee_id,
                employee_name=f"{emp.first_name} {emp.last_name or ''}".strip(),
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
        )

    return AssignmentListResponse(total=total, items=items)


@router.post("/assignments", response_model=AssignmentResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_assignment(payload: AssignmentCreate, db: Session = Depends(get_db)):
    emp = db.query(Employee).filter(Employee.employee_id == payload.employee_id).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Employee not found")

    brand = db.query(Brand).filter(Brand.brand_id == payload.brand_id).first()
    if not brand:
        raise HTTPException(status_code=400, detail="Brand not found")

    process = db.query(Process).filter(Process.process_id == payload.process_id).first()
    if not process:
        raise HTTPException(status_code=400, detail="Process not found")

    # Check qualification
    has_qual = db.query(EmployeeQualification).filter(
        EmployeeQualification.employee_id == payload.employee_id,
        EmployeeQualification.process_id == payload.process_id,
        EmployeeQualification.is_active == True
    ).first()
    # Note: Soft warning or allowance for cross-training

    # Concurrency-safe sequential assignment_id (e.g. ASG0169)
    new_id = generate_sequential_id(
        db=db,
        table_name="employee_assignments",
        id_column_name="assignment_id",
        prefix="ASG",
        pad_length=4,
        lock_key=LOCK_KEY_ASSIGNMENT
    )

    asg = EmployeeAssignment(
        assignment_id=new_id,
        employee_id=payload.employee_id,
        brand_id=payload.brand_id,
        process_id=payload.process_id,
        assignment_type=payload.assignment_type,
        priority=payload.priority,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
        is_active=payload.is_active,
        notes=payload.notes,
    )
    db.add(asg)
    db.commit()
    db.refresh(asg)

    return AssignmentResponse(
        assignment_id=asg.assignment_id,
        employee_id=asg.employee_id,
        employee_name=f"{emp.first_name} {emp.last_name or ''}".strip(),
        brand_id=asg.brand_id,
        brand_name=brand.brand_name,
        process_id=asg.process_id,
        process_code=process.process_code,
        assignment_type=asg.assignment_type,
        priority=asg.priority,
        valid_from=asg.valid_from,
        valid_to=asg.valid_to,
        is_active=asg.is_active,
        notes=asg.notes,
    )


@router.put("/assignments/{assignment_id}", response_model=AssignmentResponse, dependencies=[Depends(require_write_access)])
def update_assignment(assignment_id: str, payload: AssignmentUpdate, db: Session = Depends(get_db)):
    asg = db.query(EmployeeAssignment).filter(EmployeeAssignment.assignment_id == assignment_id).first()
    if not asg:
        raise HTTPException(status_code=404, detail="Assignment not found")

    update_data = payload.model_dump(exclude_unset=True)
    for key, val in update_data.items():
        setattr(asg, key, val)

    db.commit()
    db.refresh(asg)

    return AssignmentResponse(
        assignment_id=asg.assignment_id,
        employee_id=asg.employee_id,
        employee_name=f"{asg.employee.first_name} {asg.employee.last_name or ''}".strip(),
        brand_id=asg.brand_id,
        brand_name=asg.brand.brand_name,
        process_id=asg.process_id,
        process_code=asg.process.process_code,
        assignment_type=asg.assignment_type,
        priority=asg.priority,
        valid_from=asg.valid_from,
        valid_to=asg.valid_to,
        is_active=asg.is_active,
        notes=asg.notes,
    )


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(require_write_access)])
def delete_assignment(assignment_id: str, db: Session = Depends(get_db)):
    asg = db.query(EmployeeAssignment).filter(EmployeeAssignment.assignment_id == assignment_id).first()
    if not asg:
        raise HTTPException(status_code=404, detail="Assignment not found")
    db.delete(asg)
    db.commit()
    return {"action": "deleted", "assignment_id": assignment_id, "message": "Assignment deleted."}


# ==============================================================================
# QUALIFICATIONS
# ==============================================================================

@router.get("/qualifications", response_model=List[QualificationResponse], dependencies=[Depends(require_read_access)])
def get_qualifications(
    employee_id: Optional[str] = Query(None),
    process_id: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    db: Session = Depends(get_db)
):
    query = (
        db.query(EmployeeQualification, Process)
        .join(Process, Process.process_id == EmployeeQualification.process_id)
    )
    if employee_id:
        query = query.filter(EmployeeQualification.employee_id == employee_id)
    if process_id:
        query = query.filter(EmployeeQualification.process_id == process_id)
    if is_active is not None:
        query = query.filter(EmployeeQualification.is_active == is_active)

    quals = query.all()
    return [
        QualificationResponse(
            qualification_id=q.qualification_id,
            employee_id=q.employee_id,
            process_id=q.process_id,
            process_code=p.process_code,
            process_name=p.process_name,
            proficiency_level=q.proficiency_level,
            is_active=q.is_active,
            certified_on=q.certified_on,
        )
        for q, p in quals
    ]


@router.post("/qualifications", response_model=QualificationResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_qualification(payload: QualificationCreate, db: Session = Depends(get_db)):
    # Check duplicate
    existing = db.query(EmployeeQualification).filter(
        EmployeeQualification.employee_id == payload.employee_id,
        EmployeeQualification.process_id == payload.process_id
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Employee already holds qualification for this process")

    emp = db.query(Employee).filter(Employee.employee_id == payload.employee_id).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Employee not found")

    process = db.query(Process).filter(Process.process_id == payload.process_id).first()
    if not process:
        raise HTTPException(status_code=400, detail="Process not found")

    # Concurrency-safe sequential qualification_id (e.g. Q097)
    new_id = generate_sequential_id(
        db=db,
        table_name="employee_qualifications",
        id_column_name="qualification_id",
        prefix="Q",
        pad_length=3,
        lock_key=LOCK_KEY_QUALIFICATION
    )

    qual = EmployeeQualification(
        qualification_id=new_id,
        employee_id=payload.employee_id,
        process_id=payload.process_id,
        proficiency_level=payload.proficiency_level,
        is_active=payload.is_active,
        certified_on=payload.certified_on,
    )
    db.add(qual)
    db.commit()
    db.refresh(qual)

    return QualificationResponse(
        qualification_id=qual.qualification_id,
        employee_id=qual.employee_id,
        process_id=qual.process_id,
        process_code=process.process_code,
        process_name=process.process_name,
        proficiency_level=qual.proficiency_level,
        is_active=qual.is_active,
        certified_on=qual.certified_on,
    )


@router.put("/qualifications/{qualification_id}", response_model=QualificationResponse, dependencies=[Depends(require_write_access)])
def update_qualification(qualification_id: str, payload: QualificationUpdate, db: Session = Depends(get_db)):
    qual = db.query(EmployeeQualification).filter(EmployeeQualification.qualification_id == qualification_id).first()
    if not qual:
        raise HTTPException(status_code=404, detail="Qualification not found")

    update_data = payload.model_dump(exclude_unset=True)
    for key, val in update_data.items():
        setattr(qual, key, val)

    db.commit()
    db.refresh(qual)

    return QualificationResponse(
        qualification_id=qual.qualification_id,
        employee_id=qual.employee_id,
        process_id=qual.process_id,
        process_code=qual.process.process_code,
        process_name=qual.process.process_name,
        proficiency_level=qual.proficiency_level,
        is_active=qual.is_active,
        certified_on=qual.certified_on,
    )


@router.delete("/qualifications/{qualification_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(require_write_access)])
def delete_qualification(qualification_id: str, db: Session = Depends(get_db)):
    qual = db.query(EmployeeQualification).filter(EmployeeQualification.qualification_id == qualification_id).first()
    if not qual:
        raise HTTPException(status_code=404, detail="Qualification not found")
    db.delete(qual)
    db.commit()
    return {"action": "deleted", "qualification_id": qualification_id, "message": "Qualification deleted."}
