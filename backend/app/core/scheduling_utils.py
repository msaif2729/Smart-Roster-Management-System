from datetime import date
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_


def check_date_overlap(
    db: Session,
    model_class,
    brand_id: Optional[str] = None,
    process_id: Optional[str] = None,
    employee_id: Optional[str] = None,
    effective_from: date = None,
    effective_to: Optional[date] = None,
    exclude_id_column: Optional[str] = None,
    exclude_id_value: Optional[str] = None
) -> Optional[str]:
    """
    Check if a new or updated effective date interval [effective_from, effective_to]
    overlaps with any existing record for the given Brand+Process or Employee.
    
    Interval overlap condition:
    Two intervals [A_start, A_end] and [B_start, B_end] overlap if and only if:
    A_start <= B_end AND A_end >= B_start (with None treated as positive infinity).
    """
    query = db.query(model_class).filter(model_class.is_active == True) if hasattr(model_class, "is_active") else db.query(model_class)

    if brand_id and process_id:
        query = query.filter(model_class.brand_id == brand_id, model_class.process_id == process_id)
    elif employee_id:
        query = query.filter(model_class.employee_id == employee_id)

    if exclude_id_column and exclude_id_value:
        col = getattr(model_class, exclude_id_column)
        query = query.filter(col != exclude_id_value)

    # Condition: existing.effective_from <= new.effective_to (if new.effective_to exists)
    # AND (existing.effective_to IS NULL OR existing.effective_to >= new.effective_from)
    filters = [
        or_(
            model_class.effective_to == None,
            model_class.effective_to >= effective_from
        )
    ]
    if effective_to is not None:
        filters.append(model_class.effective_from <= effective_to)

    existing = query.filter(and_(*filters)).first()
    if existing:
        pk_cols = list(model_class.__table__.primary_key.columns.keys())
        pk_name = pk_cols[0] if pk_cols else "id"
        ex_id = getattr(existing, pk_name, "existing")
        return f"Date range [{effective_from} to {effective_to or 'Indefinite'}] overlaps with active record {ex_id} [{existing.effective_from} to {existing.effective_to or 'Indefinite'}]."
    return None


def resolve_approver_name(approver_full_name: Optional[str], reason: Optional[str]) -> Optional[str]:
    """
    Preserves and returns the approver's identity.
    If the approver is linked to an employee record, returns their full_name.
    If approved_by is NULL (e.g. system admin with no employee link), extracts
    the authenticated manager identity preserved in the audit trail reason.
    """
    if approver_full_name and approver_full_name.strip():
        return approver_full_name.strip()
    if reason:
        import re
        match = re.search(r"\[(?:Approved|Rejected) by:\s*([^\]]+?)(?:\s*-\s*[^\]]+)?\]", reason)
        if match:
            return match.group(1).strip()
    return None

