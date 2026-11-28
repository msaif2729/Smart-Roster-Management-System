from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_
from typing import List, Optional
from datetime import date

from app.db.session import get_db
from app.models.scheduling import ProcessWorkingRule
from app.models.master import Brand, Process
from app.schemas.scheduling_schemas import (
    ProcessWorkingRuleCreate,
    ProcessWorkingRuleUpdate,
    ProcessWorkingRuleResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_WORKING_RULE
from app.core.scheduling_utils import check_date_overlap

router = APIRouter(prefix="/working-rules", tags=["Process Working Rules"])


@router.get("", response_model=List[ProcessWorkingRuleResponse], dependencies=[Depends(require_read_access)])
def get_working_rules(
    brand_id: Optional[str] = Query(None),
    process_id: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    target_date: Optional[date] = Query(None, description="Filter rules active on this specific date"),
    db: Session = Depends(get_db)
):
    query = (
        db.query(
            ProcessWorkingRule,
            Brand.brand_name,
            Process.process_name
        )
        .join(Brand, ProcessWorkingRule.brand_id == Brand.brand_id)
        .join(Process, ProcessWorkingRule.process_id == Process.process_id)
    )

    if brand_id:
        query = query.filter(ProcessWorkingRule.brand_id == brand_id)
    if process_id:
        query = query.filter(ProcessWorkingRule.process_id == process_id)
    if is_active is not None:
        query = query.filter(ProcessWorkingRule.is_active == is_active)
    if target_date:
        query = query.filter(
            ProcessWorkingRule.effective_from <= target_date,
            or_(
                ProcessWorkingRule.effective_to == None,
                ProcessWorkingRule.effective_to >= target_date
            )
        )

    results = query.order_by(ProcessWorkingRule.brand_id, ProcessWorkingRule.process_id, ProcessWorkingRule.effective_from.desc()).all()

    response = []
    for rule, brand_name, process_name in results:
        data = ProcessWorkingRuleResponse.model_validate(rule)
        data.brand_name = brand_name
        data.process_name = process_name
        response.append(data)
    return response


@router.get("/{working_rule_id}", response_model=ProcessWorkingRuleResponse, dependencies=[Depends(require_read_access)])
def get_working_rule(working_rule_id: str, db: Session = Depends(get_db)):
    result = (
        db.query(ProcessWorkingRule, Brand.brand_name, Process.process_name)
        .join(Brand, ProcessWorkingRule.brand_id == Brand.brand_id)
        .join(Process, ProcessWorkingRule.process_id == Process.process_id)
        .filter(ProcessWorkingRule.working_rule_id == working_rule_id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"Working rule {working_rule_id} not found")

    rule, b_name, p_name = result
    data = ProcessWorkingRuleResponse.model_validate(rule)
    data.brand_name = b_name
    data.process_name = p_name
    return data


@router.post("", response_model=ProcessWorkingRuleResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_working_rule(payload: ProcessWorkingRuleCreate, db: Session = Depends(get_db)):
    # 1. Validate foreign keys
    if not db.query(Brand).filter(Brand.brand_id == payload.brand_id).first():
        raise HTTPException(status_code=400, detail=f"Brand {payload.brand_id} does not exist")
    if not db.query(Process).filter(Process.process_id == payload.process_id).first():
        raise HTTPException(status_code=400, detail=f"Process {payload.process_id} does not exist")

    # 2. Check date overlap for same brand and process
    overlap_error = check_date_overlap(
        db, ProcessWorkingRule,
        brand_id=payload.brand_id,
        process_id=payload.process_id,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to
    )
    if overlap_error:
        raise HTTPException(status_code=400, detail=overlap_error)

    # 3. Generate sequential ID with advisory lock
    working_rule_id = generate_sequential_id(
        db, "process_working_rules", "working_rule_id", "WR", 4, LOCK_KEY_WORKING_RULE
    )

    new_rule = ProcessWorkingRule(
        working_rule_id=working_rule_id,
        brand_id=payload.brand_id,
        process_id=payload.process_id,
        monday=payload.monday,
        tuesday=payload.tuesday,
        wednesday=payload.wednesday,
        thursday=payload.thursday,
        friday=payload.friday,
        saturday=payload.saturday,
        sunday=payload.sunday,
        public_holiday_policy=payload.public_holiday_policy,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        is_active=payload.is_active
    )
    db.add(new_rule)
    db.commit()
    db.refresh(new_rule)
    return get_working_rule(new_rule.working_rule_id, db)


@router.put("/{working_rule_id}", response_model=ProcessWorkingRuleResponse, dependencies=[Depends(require_write_access)])
def update_working_rule(working_rule_id: str, payload: ProcessWorkingRuleUpdate, db: Session = Depends(get_db)):
    rule = db.query(ProcessWorkingRule).filter(ProcessWorkingRule.working_rule_id == working_rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail=f"Working rule {working_rule_id} not found")

    new_from = payload.effective_from or rule.effective_from
    new_to = payload.effective_to if payload.effective_to is not None else rule.effective_to
    if new_to and new_to < new_from:
        raise HTTPException(status_code=400, detail="effective_to must be greater than or equal to effective_from")

    # Overlap check
    overlap_error = check_date_overlap(
        db, ProcessWorkingRule,
        brand_id=rule.brand_id,
        process_id=rule.process_id,
        effective_from=new_from,
        effective_to=new_to,
        exclude_id_column="working_rule_id",
        exclude_id_value=working_rule_id
    )
    if overlap_error:
        raise HTTPException(status_code=400, detail=overlap_error)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)

    db.commit()
    db.refresh(rule)
    return get_working_rule(working_rule_id, db)


@router.delete("/{working_rule_id}", dependencies=[Depends(require_write_access)])
def delete_working_rule(working_rule_id: str, db: Session = Depends(get_db)):
    rule = db.query(ProcessWorkingRule).filter(ProcessWorkingRule.working_rule_id == working_rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail=f"Working rule {working_rule_id} not found")
    db.delete(rule)
    db.commit()
    return {"message": f"Working rule {working_rule_id} deleted successfully"}

