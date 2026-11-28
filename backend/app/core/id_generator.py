from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import Set, Tuple


# Whitelist of authorized table and column identifiers (trusted internal constants)
ALLOWED_SEQUENTIAL_ENTITIES: Set[Tuple[str, str]] = {
    # Module 1
    ("employees", "employee_id"),
    ("pods", "pod_id"),
    ("brands", "brand_id"),
    ("processes", "process_id"),
    ("employee_assignments", "assignment_id"),
    ("employee_qualifications", "qualification_id"),
    # Module 2
    ("process_working_rules", "working_rule_id"),
    ("coverage_requirements", "coverage_requirement_id"),
    ("public_holidays", "holiday_id"),
    ("weekly_off_policies", "weekly_off_policy_id"),
    ("employee_preferences", "preference_id"),
    ("leave_requests", "leave_request_id"),
    ("employee_availability", "availability_id"),
    ("comp_offs", "comp_off_id"),
    ("shifts", "shift_id"),
    ("employee_capacity", "capacity_id"),
}


def generate_sequential_id(
    db: Session,
    table_name: str,
    id_column_name: str,
    prefix: str,
    pad_length: int,
    lock_key: int
) -> str:
    """
    Generate a strictly sequential, concurrency-safe unique ID (e.g. E031, POD05, WR0081, CR0081, H004, etc.).
    
    Uses PostgreSQL transaction-level advisory locks (pg_advisory_xact_lock).
    Concurrent requests acquire the lock sequentially, ensuring no two transactions
    ever generate the same ID. The lock automatically releases on commit or rollback.
    """
    # 0. Validate table and column against trusted internal constants
    if (table_name, id_column_name) not in ALLOWED_SEQUENTIAL_ENTITIES:
        raise ValueError(f"Unauthorized table/column for sequential ID generation: {table_name}.{id_column_name}")

    # 1. Acquire transaction-scoped advisory lock for this specific entity
    db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})

    # 2. Query all IDs from DB starting with prefix
    sql = text(f"SELECT {id_column_name} FROM {table_name} WHERE {id_column_name} LIKE :pattern")
    rows = list(db.execute(sql, {"pattern": f"{prefix}%"}).scalars().all())

    # Also inspect session.new for unflushed or uncommitted objects in the current session
    prefix_len = len(prefix)
    for obj in db.new:
        if hasattr(obj, "__tablename__") and obj.__tablename__ == table_name:
            val = getattr(obj, id_column_name, None)
            if val and str(val).startswith(prefix):
                rows.append(str(val))

    max_num = 0
    for val in rows:
        suffix = val[prefix_len:]
        if suffix.isdigit():
            max_num = max(max_num, int(suffix))

    next_num = max_num + 1
    return f"{prefix}{str(next_num).zfill(pad_length)}"


# Lock keys for distinct entities
# Module 1
LOCK_KEY_EMPLOYEE = 100001
LOCK_KEY_POD = 100002
LOCK_KEY_BRAND = 100003
LOCK_KEY_PROCESS = 100004
LOCK_KEY_ASSIGNMENT = 100005
LOCK_KEY_QUALIFICATION = 100006

# Module 2
LOCK_KEY_WORKING_RULE = 100007
LOCK_KEY_COVERAGE_REQ = 100008
LOCK_KEY_PUBLIC_HOLIDAY = 100009
LOCK_KEY_WEEKLY_OFF_POLICY = 100010
LOCK_KEY_EMPLOYEE_PREFERENCE = 100011
LOCK_KEY_LEAVE_REQUEST = 100012
LOCK_KEY_AVAILABILITY = 100013
LOCK_KEY_COMP_OFF = 100014
LOCK_KEY_SHIFT = 100015
LOCK_KEY_EMPLOYEE_CAPACITY = 100016
