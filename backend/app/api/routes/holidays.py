from fastapi import APIRouter, Depends, HTTPException, Query, status, UploadFile, File
from sqlalchemy.orm import Session
from sqlalchemy import extract
from typing import List, Optional
from datetime import date, datetime
import csv
import io

from app.db.session import get_db
from app.models.scheduling import PublicHoliday, ProcessWorkingRule
from app.models.master import Brand
from app.schemas.scheduling_schemas import (
    PublicHolidayCreate,
    PublicHolidayUpdate,
    PublicHolidayResponse,
    PublicHolidayCSVImportResult,
    HolidayCalendarCompletenessResponse
)
from app.core.dependencies import require_read_access, require_write_access
from app.core.id_generator import generate_sequential_id, LOCK_KEY_PUBLIC_HOLIDAY

router = APIRouter(prefix="/holidays", tags=["Public Holiday Management"])


@router.get("", response_model=List[PublicHolidayResponse], dependencies=[Depends(require_read_access)])
def get_holidays(
    year: Optional[int] = Query(None, description="Filter by year (e.g. 2026, 2027)"),
    month: Optional[int] = Query(None, ge=1, le=12, description="Filter by month (1-12)"),
    region_code: Optional[str] = Query(None, description="Filter by region (e.g. IN-MH)"),
    is_active: Optional[bool] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(PublicHoliday)
    if year:
        query = query.filter(extract("year", PublicHoliday.holiday_date) == year)
    if month:
        query = query.filter(extract("month", PublicHoliday.holiday_date) == month)
    if region_code:
        query = query.filter(PublicHoliday.region_code == region_code)
    if is_active is not None:
        query = query.filter(PublicHoliday.is_active == is_active)

    return query.order_by(PublicHoliday.holiday_date.asc()).all()


@router.get("/regions", response_model=List[str], dependencies=[Depends(require_read_access)])
def get_holiday_regions(db: Session = Depends(get_db)):
    """Return all distinct region codes currently present in public_holidays."""
    rows = db.query(PublicHoliday.region_code).distinct().all()
    return [r[0] for r in rows if r[0]]


@router.get("/completeness", response_model=HolidayCalendarCompletenessResponse, dependencies=[Depends(require_read_access)])
def check_holiday_completeness(
    year: int = Query(..., description="Year to check"),
    region_code: str = Query(..., description="Region code to check (e.g. IN-MH)"),
    db: Session = Depends(get_db)
):
    """
    Check if a region/year holiday calendar has been populated.
    Does NOT invent or fabricate any dates. Warns manager if zero holidays exist.
    """
    count = db.query(PublicHoliday).filter(
        extract("year", PublicHoliday.holiday_date) == year,
        PublicHoliday.region_code == region_code,
        PublicHoliday.is_active == True
    ).count()

    if count == 0:
        return HolidayCalendarCompletenessResponse(
            year=year,
            region_code=region_code,
            holiday_count=0,
            is_verified=False,
            warning_message=f"No public holidays configured for region '{region_code}' in year {year}. The roster engine will treat all days as normal operating days unless public holidays are added."
        )
    return HolidayCalendarCompletenessResponse(
        year=year,
        region_code=region_code,
        holiday_count=count,
        is_verified=True,
        warning_message=None
    )


@router.get("/check-brand-process", dependencies=[Depends(require_read_access)])
def check_brand_process_holiday(
    check_date: date = Query(..., description="Date to evaluate"),
    brand_id: str = Query(..., description="Brand ID"),
    process_id: str = Query(..., description="Process ID"),
    db: Session = Depends(get_db)
):
    """
    Evaluates whether a specific brand and process can operate on a given date.
    Checks:
    1. If a public holiday exists for the brand's region on this date.
    2. If a Process Working Rule exists and what its public_holiday_policy is ('WORK' vs 'CLOSED').
    """
    # 1. Look up brand and its region
    brand = db.query(Brand).filter(Brand.brand_id == brand_id).first()
    if not brand:
        raise HTTPException(status_code=404, detail=f"Brand {brand_id} not found")

    # In datastraw, brands default to 'IN-MH' or similar regional operating code
    region = getattr(brand, "region_code", "IN-MH") or "IN-MH"

    # 2. Check if holiday exists
    holiday = db.query(PublicHoliday).filter(
        PublicHoliday.holiday_date == check_date,
        PublicHoliday.region_code == region,
        PublicHoliday.is_active == True
    ).first()

    is_holiday = holiday is not None
    holiday_name = holiday.holiday_name if holiday else None

    # 3. Check process working rule
    rule = db.query(ProcessWorkingRule).filter(
        ProcessWorkingRule.brand_id == brand_id,
        ProcessWorkingRule.process_id == process_id,
        ProcessWorkingRule.effective_from <= check_date,
        (ProcessWorkingRule.effective_to == None) | (ProcessWorkingRule.effective_to >= check_date),
        ProcessWorkingRule.is_active == True
    ).order_by(ProcessWorkingRule.effective_from.desc()).first()

    policy = rule.public_holiday_policy if rule else "CLOSED"
    can_operate = True

    if is_holiday:
        if policy == "CLOSED":
            can_operate = False
        elif policy == "WORK":
            can_operate = True

    return {
        "date": str(check_date),
        "brand_id": brand_id,
        "process_id": process_id,
        "region_code": region,
        "is_holiday": is_holiday,
        "holiday_name": holiday_name,
        "public_holiday_policy": policy,
        "can_operate": can_operate,
        "reason": f"Holiday '{holiday_name}' policy is {policy}" if is_holiday else "Regular operating day"
    }


@router.get("/{holiday_id}", response_model=PublicHolidayResponse, dependencies=[Depends(require_read_access)])
def get_holiday(holiday_id: str, db: Session = Depends(get_db)):
    hol = db.query(PublicHoliday).filter(PublicHoliday.holiday_id == holiday_id).first()
    if not hol:
        raise HTTPException(status_code=404, detail=f"Holiday {holiday_id} not found")
    return hol


@router.post("", response_model=PublicHolidayResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_access)])
def create_holiday(payload: PublicHolidayCreate, db: Session = Depends(get_db)):
    # Validate uniqueness of (holiday_date, region_code)
    existing = db.query(PublicHoliday).filter(
        PublicHoliday.holiday_date == payload.holiday_date,
        PublicHoliday.region_code == payload.region_code
    ).first()
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"A holiday '{existing.holiday_name}' already exists for date {payload.holiday_date} and region {payload.region_code}"
        )

    holiday_id = generate_sequential_id(
        db, "public_holidays", "holiday_id", "H", 3, LOCK_KEY_PUBLIC_HOLIDAY
    )

    new_hol = PublicHoliday(
        holiday_id=holiday_id,
        holiday_name=payload.holiday_name,
        holiday_date=payload.holiday_date,
        region_code=payload.region_code,
        is_active=payload.is_active
    )
    db.add(new_hol)
    db.commit()
    db.refresh(new_hol)
    return new_hol


@router.post("/import-csv", response_model=PublicHolidayCSVImportResult, dependencies=[Depends(require_write_access)])
async def import_holidays_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """
    Import public holidays from CSV.
    Expected CSV columns: holiday_name, holiday_date (YYYY-MM-DD), region_code, is_active (optional).
    """
    content = await file.read()
    try:
        text_content = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text_content = content.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text_content))
    imported = 0
    skipped = 0
    errors = []
    seen_in_batch: set = set()

    for idx, row in enumerate(reader, start=2):
        name = row.get("holiday_name", "").strip()
        date_str = row.get("holiday_date", "").strip()
        region = row.get("region_code", "").strip()
        active_str = row.get("is_active", "true").strip().lower()
        is_active = active_str not in ("false", "0", "no")

        if not name or not date_str or not region:
            errors.append(f"Row {idx}: missing required fields (holiday_name, holiday_date, region_code)")
            skipped += 1
            continue

        try:
            h_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            errors.append(f"Row {idx}: invalid date format '{date_str}' (expected YYYY-MM-DD)")
            skipped += 1
            continue

        # Check duplicate within this CSV batch
        if (h_date, region) in seen_in_batch:
            errors.append(f"Row {idx}: duplicate date '{date_str}' for region '{region}' in this CSV file ({name})")
            skipped += 1
            continue

        # Check existing in database
        existing = db.query(PublicHoliday).filter(
            PublicHoliday.holiday_date == h_date,
            PublicHoliday.region_code == region
        ).first()
        if existing:
            errors.append(f"Row {idx}: holiday for {date_str} and region {region} already exists ({existing.holiday_name})")
            skipped += 1
            continue

        new_id = generate_sequential_id(
            db, "public_holidays", "holiday_id", "H", 3, LOCK_KEY_PUBLIC_HOLIDAY
        )
        hol = PublicHoliday(
            holiday_id=new_id,
            holiday_name=name,
            holiday_date=h_date,
            region_code=region,
            is_active=is_active
        )
        db.add(hol)
        seen_in_batch.add((h_date, region))
        imported += 1

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"Failed to commit CSV holidays to database: {str(exc)}"
        )
    return PublicHolidayCSVImportResult(
        imported_count=imported,
        skipped_count=skipped,
        errors=errors
    )


@router.put("/{holiday_id}", response_model=PublicHolidayResponse, dependencies=[Depends(require_write_access)])
def update_holiday(holiday_id: str, payload: PublicHolidayUpdate, db: Session = Depends(get_db)):
    hol = db.query(PublicHoliday).filter(PublicHoliday.holiday_id == holiday_id).first()
    if not hol:
        raise HTTPException(status_code=404, detail=f"Holiday {holiday_id} not found")

    new_date = payload.holiday_date or hol.holiday_date
    new_region = payload.region_code or hol.region_code

    if payload.holiday_date or payload.region_code:
        existing = db.query(PublicHoliday).filter(
            PublicHoliday.holiday_date == new_date,
            PublicHoliday.region_code == new_region,
            PublicHoliday.holiday_id != holiday_id
        ).first()
        if existing:
            raise HTTPException(
                status_code=400,
                detail=f"A holiday already exists for {new_date} and region {new_region}"
            )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(hol, field, value)

    db.commit()
    db.refresh(hol)
    return hol


@router.delete("/{holiday_id}", dependencies=[Depends(require_write_access)])
def delete_holiday(holiday_id: str, db: Session = Depends(get_db)):
    hol = db.query(PublicHoliday).filter(PublicHoliday.holiday_id == holiday_id).first()
    if not hol:
        raise HTTPException(status_code=404, detail=f"Holiday {holiday_id} not found")
    db.delete(hol)
    db.commit()
    return {"message": f"Holiday {holiday_id} deleted successfully"}

