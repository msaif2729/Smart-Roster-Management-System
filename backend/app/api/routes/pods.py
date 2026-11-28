from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List
from app.db.session import get_db
from app.models.master import Pod, Employee
from app.core.id_generator import generate_sequential_id, LOCK_KEY_POD
from app.core.dependencies import require_write_access, require_read_access
from app.schemas.master_schemas import (
    PodCreate,
    PodUpdate,
    PodResponse,
    PodDetailResponse,
    PodMemberBrief,
)

router = APIRouter(prefix="/pods", tags=["Pods"])


@router.get("", response_model=List[PodResponse], dependencies=[Depends(require_read_access)])
def get_pods(db: Session = Depends(get_db)):
    pods = db.query(Pod).order_by(Pod.pod_code).all()
    results = []
    for pod in pods:
        member_cnt = db.query(func.count(Employee.employee_id)).filter(Employee.pod_id == pod.pod_id).scalar()
        lead_name = f"{pod.lead.first_name} {pod.lead.last_name or ''}".strip() if pod.lead else None
        results.append(
            PodResponse(
                pod_id=pod.pod_id,
                pod_code=pod.pod_code,
                pod_name=pod.pod_name,
                lead_employee_id=pod.lead_employee_id,
                description=pod.description,
                created_at=pod.created_at,
                lead_name=lead_name,
                member_count=member_cnt or 0,
            )
        )
    return results


@router.get("/{pod_id}", response_model=PodDetailResponse, dependencies=[Depends(require_read_access)])
def get_pod_detail(pod_id: str, db: Session = Depends(get_db)):
    pod = db.query(Pod).filter(Pod.pod_id == pod_id).first()
    if not pod:
        raise HTTPException(status_code=404, detail="Pod not found")

    members = db.query(Employee).filter(Employee.pod_id == pod_id).order_by(Employee.employee_code).all()
    lead_name = f"{pod.lead.first_name} {pod.lead.last_name or ''}".strip() if pod.lead else None

    return PodDetailResponse(
        pod_id=pod.pod_id,
        pod_code=pod.pod_code,
        pod_name=pod.pod_name,
        lead_employee_id=pod.lead_employee_id,
        description=pod.description,
        created_at=pod.created_at,
        lead_name=lead_name,
        member_count=len(members),
        members=[
            PodMemberBrief(
                employee_id=m.employee_id,
                employee_code=m.employee_code,
                first_name=m.first_name,
                last_name=m.last_name,
                email=m.email,
                employment_status=m.employment_status,
            )
            for m in members
        ],
    )


@router.post("", response_model=PodResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_pod(payload: PodCreate, db: Session = Depends(get_db)):
    if db.query(Pod).filter(Pod.pod_code == payload.pod_code).first():
        raise HTTPException(status_code=400, detail="Pod code already exists")
    if db.query(Pod).filter(Pod.pod_name == payload.pod_name).first():
        raise HTTPException(status_code=400, detail="Pod name already exists")

    if payload.lead_employee_id:
        if not db.query(Employee).filter(Employee.employee_id == payload.lead_employee_id).first():
            raise HTTPException(status_code=400, detail="Lead employee does not exist")

    # Concurrency-safe sequential pod_id (e.g. POD05)
    new_id = generate_sequential_id(
        db=db,
        table_name="pods",
        id_column_name="pod_id",
        prefix="POD",
        pad_length=2,
        lock_key=LOCK_KEY_POD
    )

    pod = Pod(
        pod_id=new_id,
        pod_code=payload.pod_code,
        pod_name=payload.pod_name,
        lead_employee_id=payload.lead_employee_id,
        description=payload.description,
    )
    db.add(pod)
    db.commit()
    db.refresh(pod)

    lead_name = f"{pod.lead.first_name} {pod.lead.last_name or ''}".strip() if pod.lead else None
    return PodResponse(
        pod_id=pod.pod_id,
        pod_code=pod.pod_code,
        pod_name=pod.pod_name,
        lead_employee_id=pod.lead_employee_id,
        description=pod.description,
        created_at=pod.created_at,
        lead_name=lead_name,
        member_count=0,
    )


@router.put("/{pod_id}", response_model=PodResponse, dependencies=[Depends(require_write_access)])
def update_pod(pod_id: str, payload: PodUpdate, db: Session = Depends(get_db)):
    pod = db.query(Pod).filter(Pod.pod_id == pod_id).first()
    if not pod:
        raise HTTPException(status_code=404, detail="Pod not found")

    update_data = payload.model_dump(exclude_unset=True)

    if "pod_code" in update_data and update_data["pod_code"] != pod.pod_code:
        if db.query(Pod).filter(Pod.pod_code == update_data["pod_code"]).first():
            raise HTTPException(status_code=400, detail="Pod code already exists")

    if "pod_name" in update_data and update_data["pod_name"] != pod.pod_name:
        if db.query(Pod).filter(Pod.pod_name == update_data["pod_name"]).first():
            raise HTTPException(status_code=400, detail="Pod name already exists")

    if "lead_employee_id" in update_data and update_data["lead_employee_id"]:
        if not db.query(Employee).filter(Employee.employee_id == update_data["lead_employee_id"]).first():
            raise HTTPException(status_code=400, detail="Lead employee does not exist")

    for key, val in update_data.items():
        setattr(pod, key, val)

    db.commit()
    db.refresh(pod)

    member_cnt = db.query(func.count(Employee.employee_id)).filter(Employee.pod_id == pod.pod_id).scalar()
    lead_name = f"{pod.lead.first_name} {pod.lead.last_name or ''}".strip() if pod.lead else None
    return PodResponse(
        pod_id=pod.pod_id,
        pod_code=pod.pod_code,
        pod_name=pod.pod_name,
        lead_employee_id=pod.lead_employee_id,
        description=pod.description,
        created_at=pod.created_at,
        lead_name=lead_name,
        member_count=member_cnt or 0,
    )


@router.delete("/{pod_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(require_write_access)])
def delete_pod(pod_id: str, db: Session = Depends(get_db)):
    """
    Delete an operational pod if no employees are assigned to it.
    """
    pod = db.query(Pod).filter(Pod.pod_id == pod_id).first()
    if not pod:
        raise HTTPException(status_code=404, detail="Pod not found")

    member_count = db.query(Employee).filter(Employee.pod_id == pod_id).count()
    if member_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete pod '{pod.pod_name}': {member_count} employee(s) are assigned to it. Reassign employees first."
        )

    db.delete(pod)
    db.commit()
    return {"action": "deleted", "pod_id": pod_id, "message": f"Pod '{pod.pod_name}' deleted."}
