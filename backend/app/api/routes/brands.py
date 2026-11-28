from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from typing import Optional, List
from app.db.session import get_db
from app.models.master import Brand, EmployeeAssignment, Process
from app.core.id_generator import generate_sequential_id, LOCK_KEY_BRAND
from app.core.dependencies import require_write_access, require_read_access
from app.schemas.master_schemas import (
    BrandCreate,
    BrandUpdate,
    BrandResponse,
    BrandDetailResponse,
    BrandListResponse,
    AssignmentBrief,
)

router = APIRouter(prefix="/brands", tags=["Brands"])


@router.get("", response_model=BrandListResponse, dependencies=[Depends(require_read_access)])
def get_brands(
    search: Optional[str] = Query(None, description="Search by code or brand name"),
    staffing_type: Optional[str] = Query(None, description="SINGLE_PRIMARY or MULTI_PRIMARY"),
    active: Optional[bool] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = db.query(Brand)

    if staffing_type:
        query = query.filter(Brand.staffing_type == staffing_type)

    if active is not None:
        query = query.filter(Brand.active == active)

    if search:
        search_fmt = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(Brand.brand_name).like(search_fmt),
                func.lower(Brand.brand_code).like(search_fmt),
            )
        )

    total = query.count()
    brands = query.order_by(Brand.brand_code).offset(skip).limit(limit).all()

    items = []
    for b in brands:
        assigned_cnt = (
            db.query(func.count(func.distinct(EmployeeAssignment.employee_id)))
            .filter(EmployeeAssignment.brand_id == b.brand_id, EmployeeAssignment.is_active == True)
            .scalar()
        )
        resp = BrandResponse.model_validate(b)
        resp.assigned_employee_count = assigned_cnt or 0
        items.append(resp)

    return BrandListResponse(total=total, items=items)


@router.get("/{brand_id}", response_model=BrandDetailResponse, dependencies=[Depends(require_read_access)])
def get_brand_detail(brand_id: str, db: Session = Depends(get_db)):
    brand = db.query(Brand).filter(Brand.brand_id == brand_id).first()
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")

    resp = BrandDetailResponse.model_validate(brand)

    # Load assignments
    asgs = (
        db.query(EmployeeAssignment, Process)
        .join(Process, Process.process_id == EmployeeAssignment.process_id)
        .filter(EmployeeAssignment.brand_id == brand_id)
        .order_by(EmployeeAssignment.priority)
        .all()
    )
    resp.assignments = [
        AssignmentBrief(
            assignment_id=a.assignment_id,
            brand_id=a.brand_id,
            brand_name=brand.brand_name,
            process_id=a.process_id,
            process_code=p.process_code,
            assignment_type=a.assignment_type,
            priority=a.priority,
            valid_from=a.valid_from,
            valid_to=a.valid_to,
            is_active=a.is_active,
            notes=a.notes,
        )
        for a, p in asgs
    ]
    resp.assigned_employee_count = len(set(a.employee_id for a, _ in asgs if a.is_active))
    return resp


@router.post("", response_model=BrandResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_brand(payload: BrandCreate, db: Session = Depends(get_db)):
    if db.query(Brand).filter(Brand.brand_code == payload.brand_code).first():
        raise HTTPException(status_code=400, detail="Brand code already exists")
    if db.query(Brand).filter(Brand.brand_name == payload.brand_name).first():
        raise HTTPException(status_code=400, detail="Brand name already exists")

    # Concurrency-safe sequential brand_id (e.g. B021)
    new_id = generate_sequential_id(
        db=db,
        table_name="brands",
        id_column_name="brand_id",
        prefix="B",
        pad_length=3,
        lock_key=LOCK_KEY_BRAND
    )

    brand = Brand(
        brand_id=new_id,
        brand_code=payload.brand_code,
        brand_name=payload.brand_name,
        staffing_type=payload.staffing_type,
        region_code=payload.region_code,
        timezone=payload.timezone,
        active=payload.active,
        description=payload.description,
    )
    db.add(brand)
    db.commit()
    db.refresh(brand)

    resp = BrandResponse.model_validate(brand)
    resp.assigned_employee_count = 0
    return resp


@router.put("/{brand_id}", response_model=BrandResponse, dependencies=[Depends(require_write_access)])
def update_brand(brand_id: str, payload: BrandUpdate, db: Session = Depends(get_db)):
    brand = db.query(Brand).filter(Brand.brand_id == brand_id).first()
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")

    update_data = payload.model_dump(exclude_unset=True)

    if "brand_code" in update_data and update_data["brand_code"] != brand.brand_code:
        if db.query(Brand).filter(Brand.brand_code == update_data["brand_code"]).first():
            raise HTTPException(status_code=400, detail="Brand code already in use")

    if "brand_name" in update_data and update_data["brand_name"] != brand.brand_name:
        if db.query(Brand).filter(Brand.brand_name == update_data["brand_name"]).first():
            raise HTTPException(status_code=400, detail="Brand name already in use")

    for key, val in update_data.items():
        setattr(brand, key, val)

    db.commit()
    db.refresh(brand)

    assigned_cnt = (
        db.query(func.count(func.distinct(EmployeeAssignment.employee_id)))
        .filter(EmployeeAssignment.brand_id == brand.brand_id, EmployeeAssignment.is_active == True)
        .scalar()
    )
    resp = BrandResponse.model_validate(brand)
    resp.assigned_employee_count = assigned_cnt or 0
    return resp


@router.patch("/{brand_id}/status", response_model=BrandResponse, dependencies=[Depends(require_write_access)])
def toggle_brand_active(brand_id: str, active: bool = Query(...), db: Session = Depends(get_db)):
    brand = db.query(Brand).filter(Brand.brand_id == brand_id).first()
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")

    brand.active = active
    db.commit()
    db.refresh(brand)

    resp = BrandResponse.model_validate(brand)
    return resp


@router.delete("/{brand_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(require_write_access)])
def delete_brand(
    brand_id: str,
    force: bool = Query(False, description="If True and no assignments exist, deletes brand"),
    db: Session = Depends(get_db)
):
    """
    Deactivate or remove brand. Prevents accidental deletion if assigned.
    """
    brand = db.query(Brand).filter(Brand.brand_id == brand_id).first()
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")

    asg_count = db.query(EmployeeAssignment).filter(EmployeeAssignment.brand_id == brand_id).count()
    if asg_count > 0 and not force:
        brand.active = False
        db.commit()
        return {"action": "deactivated", "brand_id": brand_id, "message": f"Brand '{brand.brand_name}' deactivated due to existing assignments."}

    db.delete(brand)
    db.commit()
    return {"action": "deleted", "brand_id": brand_id, "message": f"Brand '{brand.brand_name}' deleted."}
