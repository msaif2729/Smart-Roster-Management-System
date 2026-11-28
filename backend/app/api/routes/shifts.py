from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from typing import List, Optional
from decimal import Decimal

from app.db.session import get_db
from app.models.scheduling import Shift
from app.schemas.scheduling_schemas import (
    ShiftCreate,
    ShiftUpdate,
    ShiftResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_SHIFT

router = APIRouter(prefix="/shifts", tags=["Shift Management"])


def _build_shift_response(shift: Shift) -> ShiftResponse:
    start_m = shift.start_time.hour * 60 + shift.start_time.minute
    end_m = shift.end_time.hour * 60 + shift.end_time.minute

    if end_m <= start_m:
        is_overnight = True
        total_span = (24 * 60 - start_m) + end_m
    else:
        is_overnight = False
        total_span = end_m - start_m

    work_minutes = max(0, total_span - shift.break_minutes)
    work_hours = Decimal(f"{work_minutes / 60:.2f}")

    data = ShiftResponse.model_validate(shift)
    data.is_overnight = is_overnight
    data.duration_minutes = total_span
    data.work_duration_hours = work_hours
    return data


@router.get("", response_model=List[ShiftResponse], dependencies=[Depends(require_read_access)])
def get_shifts(is_active: Optional[bool] = Query(None), db: Session = Depends(get_db)):
    query = db.query(Shift)
    if is_active is not None:
        query = query.filter(Shift.is_active == is_active)
    shifts = query.order_by(Shift.start_time.asc()).all()
    return [_build_shift_response(s) for s in shifts]


@router.get("/{shift_id}", response_model=ShiftResponse, dependencies=[Depends(require_read_access)])
def get_shift(shift_id: str, db: Session = Depends(get_db)):
    shift = db.query(Shift).filter(Shift.shift_id == shift_id).first()
    if not shift:
        raise HTTPException(status_code=404, detail=f"Shift {shift_id} not found")
    return _build_shift_response(shift)


@router.post("", response_model=ShiftResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_shift(payload: ShiftCreate, db: Session = Depends(get_db)):
    existing = db.query(Shift).filter(Shift.shift_code == payload.shift_code).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Shift code '{payload.shift_code}' already exists")

    shift_id = generate_sequential_id(
        db, "shifts", "shift_id", "SH", 3, LOCK_KEY_SHIFT
    )

    new_shift = Shift(
        shift_id=shift_id,
        shift_code=payload.shift_code.upper().strip(),
        shift_name=payload.shift_name.strip(),
        start_time=payload.start_time,
        end_time=payload.end_time,
        break_minutes=payload.break_minutes,
        is_active=payload.is_active
    )
    db.add(new_shift)
    db.commit()
    db.refresh(new_shift)
    return _build_shift_response(new_shift)


@router.put("/{shift_id}", response_model=ShiftResponse, dependencies=[Depends(require_write_access)])
def update_shift(shift_id: str, payload: ShiftUpdate, db: Session = Depends(get_db)):
    shift = db.query(Shift).filter(Shift.shift_id == shift_id).first()
    if not shift:
        raise HTTPException(status_code=404, detail=f"Shift {shift_id} not found")

    new_start = payload.start_time or shift.start_time
    new_end = payload.end_time or shift.end_time
    new_break = payload.break_minutes if payload.break_minutes is not None else shift.break_minutes

    start_m = new_start.hour * 60 + new_start.minute
    end_m = new_end.hour * 60 + new_end.minute
    total_span = (24 * 60 - start_m) + end_m if end_m <= start_m else (end_m - start_m)

    if new_break >= total_span:
        raise HTTPException(
            status_code=400,
            detail=f"Break duration ({new_break}m) cannot exceed or equal total shift duration ({total_span}m)"
        )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(shift, field, value)

    db.commit()
    db.refresh(shift)
    return _build_shift_response(shift)


@router.patch("/{shift_id}/status", response_model=ShiftResponse, dependencies=[Depends(require_write_access)])
def toggle_shift_status(shift_id: str, is_active: bool, db: Session = Depends(get_db)):
    shift = db.query(Shift).filter(Shift.shift_id == shift_id).first()
    if not shift:
        raise HTTPException(status_code=404, detail=f"Shift {shift_id} not found")
    shift.is_active = is_active
    db.commit()
    db.refresh(shift)
    return _build_shift_response(shift)


@router.delete("/{shift_id}", dependencies=[Depends(require_write_access)])
def delete_shift(shift_id: str, db: Session = Depends(get_db)):
    shift = db.query(Shift).filter(Shift.shift_id == shift_id).first()
    if not shift:
        raise HTTPException(status_code=404, detail=f"Shift {shift_id} not found")
    db.delete(shift)
    db.commit()
    return {"message": f"Shift {shift_id} deleted successfully"}

