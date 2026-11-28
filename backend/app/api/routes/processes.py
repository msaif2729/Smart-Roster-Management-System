from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List
from app.db.session import get_db
from app.models.master import Process, EmployeeQualification, EmployeeAssignment
from app.core.id_generator import generate_sequential_id, LOCK_KEY_PROCESS
from app.core.dependencies import require_write_access, require_read_access
from app.schemas.master_schemas import (
    ProcessCreate,
    ProcessUpdate,
    ProcessResponse,
)

router = APIRouter(prefix="/processes", tags=["Processes"])


@router.get("", response_model=List[ProcessResponse], dependencies=[Depends(require_read_access)])
def get_processes(active: bool = Query(None), db: Session = Depends(get_db)):
    query = db.query(Process)
    if active is not None:
        query = query.filter(Process.active == active)

    processes = query.order_by(Process.process_code).all()
    results = []
    for p in processes:
        qualified_cnt = (
            db.query(func.count(EmployeeQualification.qualification_id))
            .filter(EmployeeQualification.process_id == p.process_id, EmployeeQualification.is_active == True)
            .scalar()
        )
        resp = ProcessResponse.model_validate(p)
        resp.qualified_employee_count = qualified_cnt or 0
        results.append(resp)
    return results


@router.get("/{process_id}", response_model=ProcessResponse, dependencies=[Depends(require_read_access)])
def get_process_detail(process_id: str, db: Session = Depends(get_db)):
    p = db.query(Process).filter(Process.process_id == process_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Process not found")

    qualified_cnt = (
        db.query(func.count(EmployeeQualification.qualification_id))
        .filter(EmployeeQualification.process_id == p.process_id, EmployeeQualification.is_active == True)
        .scalar()
    )
    resp = ProcessResponse.model_validate(p)
    resp.qualified_employee_count = qualified_cnt or 0
    return resp


@router.post("", response_model=ProcessResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_process(payload: ProcessCreate, db: Session = Depends(get_db)):
    if db.query(Process).filter(Process.process_code == payload.process_code).first():
        raise HTTPException(status_code=400, detail="Process code already exists")
    if db.query(Process).filter(Process.process_name == payload.process_name).first():
        raise HTTPException(status_code=400, detail="Process name already exists")

    # Concurrency-safe sequential process_id (e.g. P005)
    new_id = generate_sequential_id(
        db=db,
        table_name="processes",
        id_column_name="process_id",
        prefix="P",
        pad_length=3,
        lock_key=LOCK_KEY_PROCESS
    )

    process = Process(
        process_id=new_id,
        process_code=payload.process_code,
        process_name=payload.process_name,
        description=payload.description,
        default_daily_hours=payload.default_daily_hours,
        active=payload.active,
    )
    db.add(process)
    db.commit()
    db.refresh(process)

    resp = ProcessResponse.model_validate(process)
    resp.qualified_employee_count = 0
    return resp


@router.put("/{process_id}", response_model=ProcessResponse, dependencies=[Depends(require_write_access)])
def update_process(process_id: str, payload: ProcessUpdate, db: Session = Depends(get_db)):
    process = db.query(Process).filter(Process.process_id == process_id).first()
    if not process:
        raise HTTPException(status_code=404, detail="Process not found")

    update_data = payload.model_dump(exclude_unset=True)

    if "process_code" in update_data and update_data["process_code"] != process.process_code:
        if db.query(Process).filter(Process.process_code == update_data["process_code"]).first():
            raise HTTPException(status_code=400, detail="Process code already in use")

    if "process_name" in update_data and update_data["process_name"] != process.process_name:
        if db.query(Process).filter(Process.process_name == update_data["process_name"]).first():
            raise HTTPException(status_code=400, detail="Process name already in use")

    for key, val in update_data.items():
        setattr(process, key, val)

    db.commit()
    db.refresh(process)

    qualified_cnt = (
        db.query(func.count(EmployeeQualification.qualification_id))
        .filter(EmployeeQualification.process_id == process.process_id, EmployeeQualification.is_active == True)
        .scalar()
    )
    resp = ProcessResponse.model_validate(process)
    resp.qualified_employee_count = qualified_cnt or 0
    return resp


@router.patch("/{process_id}/status", response_model=ProcessResponse, dependencies=[Depends(require_write_access)])
def toggle_process_status(process_id: str, active: bool = Query(...), db: Session = Depends(get_db)):
    p = db.query(Process).filter(Process.process_id == process_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Process not found")

    p.active = active
    db.commit()
    db.refresh(p)

    resp = ProcessResponse.model_validate(p)
    return resp


@router.delete("/{process_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(require_write_access)])
def delete_process(process_id: str, db: Session = Depends(get_db)):
    p = db.query(Process).filter(Process.process_id == process_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Process not found")

    qual_count = db.query(EmployeeQualification).filter(EmployeeQualification.process_id == process_id).count()
    asg_count = db.query(EmployeeAssignment).filter(EmployeeAssignment.process_id == process_id).count()
    if qual_count > 0 or asg_count > 0:
        p.active = False
        db.commit()
        return {
            "action": "deactivated",
            "process_id": process_id,
            "message": f"Process '{p.process_name}' deactivated due to active qualifications or assignments."
        }

    db.delete(p)
    db.commit()
    return {"action": "deleted", "process_id": process_id, "message": f"Process '{p.process_name}' deleted."}
