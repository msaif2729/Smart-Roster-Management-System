from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_
from typing import List, Optional
from datetime import date

from app.db.session import get_db
from app.models.scheduling import CoverageRequirement
from app.models.master import Brand, Process
from app.schemas.scheduling_schemas import (
    CoverageRequirementCreate,
    CoverageRequirementUpdate,
    CoverageRequirementResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_COVERAGE_REQ
from app.core.scheduling_utils import check_date_overlap

router = APIRouter(prefix="/coverage-requirements", tags=["Coverage Requirements"])


@router.get("", response_model=List[CoverageRequirementResponse], dependencies=[Depends(require_read_access)])
def get_coverage_requirements(
    brand_id: Optional[str] = Query(None),
    process_id: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    target_date: Optional[date] = Query(None),
    db: Session = Depends(get_db)
):
    query = (
        db.query(
            CoverageRequirement,
            Brand.brand_name,
            Process.process_name
        )
        .join(Brand, CoverageRequirement.brand_id == Brand.brand_id)
        .join(Process, CoverageRequirement.process_id == Process.process_id)
    )

    if brand_id:
        query = query.filter(CoverageRequirement.brand_id == brand_id)
    if process_id:
        query = query.filter(CoverageRequirement.process_id == process_id)
    if is_active is not None:
        query = query.filter(CoverageRequirement.is_active == is_active)
    if target_date:
        query = query.filter(
            CoverageRequirement.effective_from <= target_date,
            or_(
                CoverageRequirement.effective_to == None,
                CoverageRequirement.effective_to >= target_date
            )
        )

    results = query.order_by(CoverageRequirement.brand_id, CoverageRequirement.process_id, CoverageRequirement.effective_from.desc()).all()

    response = []
    for req, b_name, p_name in results:
        data = CoverageRequirementResponse.model_validate(req)
        data.brand_name = b_name
        data.process_name = p_name
        response.append(data)
    return response


@router.get("/{coverage_requirement_id}", response_model=CoverageRequirementResponse, dependencies=[Depends(require_read_access)])
def get_coverage_requirement(coverage_requirement_id: str, db: Session = Depends(get_db)):
    result = (
        db.query(CoverageRequirement, Brand.brand_name, Process.process_name)
        .join(Brand, CoverageRequirement.brand_id == Brand.brand_id)
        .join(Process, CoverageRequirement.process_id == Process.process_id)
        .filter(CoverageRequirement.coverage_requirement_id == coverage_requirement_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Coverage requirement {coverage_requirement_id} not found")

    req, b_name, p_name = result
    data = CoverageRequirementResponse.model_validate(req)
    data.brand_name = b_name
    data.process_name = p_name
    return data


@router.post("", response_model=CoverageRequirementResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_coverage_requirement(payload: CoverageRequirementCreate, db: Session = Depends(get_db)):
    # 1. Foreign keys
    if not db.query(Brand).filter(Brand.brand_id == payload.brand_id).first():
        raise HTTPException(status_code=400, detail=f"Brand {payload.brand_id} does not exist")
    if not db.query(Process).filter(Process.process_id == payload.process_id).first():
        raise HTTPException(status_code=400, detail=f"Process {payload.process_id} does not exist")

    # 2. Overlap check
    overlap_error = check_date_overlap(
        db, CoverageRequirement,
        brand_id=payload.brand_id,
        process_id=payload.process_id,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to
    )
    if overlap_error:
        raise HTTPException(status_code=400, detail=overlap_error)

    # 3. ID generation
    coverage_id = generate_sequential_id(
        db, "coverage_requirements", "coverage_requirement_id", "CR", 4, LOCK_KEY_COVERAGE_REQ
    )

    new_req = CoverageRequirement(
        coverage_requirement_id=coverage_id,
        brand_id=payload.brand_id,
        process_id=payload.process_id,
        minimum_staff=payload.minimum_staff,
        maximum_staff=payload.maximum_staff,
        required_hours_per_employee=payload.required_hours_per_employee,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        is_active=payload.is_active
    )
    db.add(new_req)
    db.commit()
    db.refresh(new_req)
    return get_coverage_requirement(new_req.coverage_requirement_id, db)


@router.put("/{coverage_requirement_id}", response_model=CoverageRequirementResponse, dependencies=[Depends(require_write_access)])
def update_coverage_requirement(coverage_requirement_id: str, payload: CoverageRequirementUpdate, db: Session = Depends(get_db)):
    req = db.query(CoverageRequirement).filter(CoverageRequirement.coverage_requirement_id == coverage_requirement_id).first()
    if not req:
        raise HTTPException(status_code=404, detail=f"Coverage requirement {coverage_requirement_id} not found")

    new_from = payload.effective_from or req.effective_from
    new_to = payload.effective_to if payload.effective_to is not None else req.effective_to
    if new_to and new_to < new_from:
        raise HTTPException(status_code=400, detail="effective_to must be greater than or equal to effective_from")

    overlap_error = check_date_overlap(
        db, CoverageRequirement,
        brand_id=req.brand_id,
        process_id=req.process_id,
        effective_from=new_from,
        effective_to=new_to,
        exclude_id_column="coverage_requirement_id",
        exclude_id_value=coverage_requirement_id
    )
    if overlap_error:
        raise HTTPException(status_code=400, detail=overlap_error)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(req, field, value)

    db.commit()
    db.refresh(req)
    return get_coverage_requirement(coverage_requirement_id, db)


@router.delete("/{coverage_requirement_id}", dependencies=[Depends(require_write_access)])
def delete_coverage_requirement(coverage_requirement_id: str, db: Session = Depends(get_db)):
    req = db.query(CoverageRequirement).filter(CoverageRequirement.coverage_requirement_id == coverage_requirement_id).first()
    if not req:
        raise HTTPException(status_code=404, detail=f"Coverage requirement {coverage_requirement_id} not found")
    db.delete(req)
    db.commit()
    return {"message": f"Coverage requirement {coverage_requirement_id} deleted successfully"}

