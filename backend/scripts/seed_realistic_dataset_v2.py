"""Idempotent seed script for the DataStraw V2 realistic development dataset.

Strictly targets a separate development database (default: ``datastraw_roster_v2_dev``)
and refuses to run against ``datastraw_roster_recovery`` or ``datastraw_roster``.

Usage (PowerShell):
    cd D:\\MyFolder\\roster\\backend
    $env:SEED_V2_DATABASE_URL = "postgresql+psycopg2://postgres:saif2729@localhost:5432/datastraw_roster_v2_dev"
    .\\.venv\\Scripts\\python.exe scripts\\seed_realistic_dataset_v2.py
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, time, timezone
import os
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

# Ensure backend root is importable when invoked as `python scripts/seed_realistic_dataset_v2.py`
BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.security import hash_password
from app.models.auth import AppUser
from app.models.master import (
    Brand,
    Employee,
    EmployeeAssignment,
    EmployeeQualification,
    Pod,
    Process,
)
from app.models.scheduling import (
    CompOff,
    CoverageRequirement,
    EmployeeAvailability,
    EmployeeCapacity,
    EmployeePreference,
    LeaveRequest,
    ProcessWorkingRule,
    PublicHoliday,
    SchedulingDefault,
    Shift,
    WeeklyOffPolicy,
    WeeklyOffPolicyDay,
)


PROTECTED_DATABASES = frozenset({"datastraw_roster_recovery", "datastraw_roster"})
DEFAULT_DEV_DATABASE = "datastraw_roster_v2_dev"
REQUIRED_ALEMBIC_REVISION = "0008_weekly_off_and_pref_groups"
EFFECTIVE_START_DATE = date(2026, 1, 1)


# =============================================================================
# MASTER DATA DEFINITIONS (30 Employees, 4 Pods, 20 Brands, 4 Processes, 3 Shifts)
# =============================================================================

PODS_DATA: List[Tuple[str, str, str, str, str]] = [
    ("POD01", "POD-A", "Customer Operations", "E001", "Customer support and flagship D2C operations"),
    ("POD02", "POD-B", "Conversion Operations", "E002", "Abandoned cart recovery and multi-brand operations"),
    ("POD03", "POD-C", "Delivery Operations", "E003", "NDR tracking and delivery escalation operations"),
    ("POD04", "POD-D", "Retention & Strategic Accounts", "E004", "Retention workflows and strategic multi-brand accounts"),
]

# Synthetic assessment demo employees (example.com emails)
EMPLOYEES_DATA: List[Tuple[str, str, str, str, str]] = [
    ("E001", "EMP-001", "Rahul", "Verma", "POD01"),
    ("E002", "EMP-002", "Ayesha", "Khan", "POD02"),
    ("E003", "EMP-003", "Sameer", "Patel", "POD03"),
    ("E004", "EMP-004", "Ali", "Raza", "POD04"),
    ("E005", "EMP-005", "Mohammed", "Ansari", "POD01"),
    ("E006", "EMP-006", "Sara", "Deshmukh", "POD02"),
    ("E007", "EMP-007", "Arman", "Shaikh", "POD03"),
    ("E008", "EMP-008", "Zoya", "Siddiqui", "POD04"),
    ("E009", "EMP-009", "Imran", "Qureshi", "POD01"),
    ("E010", "EMP-010", "Fatima", "Mirza", "POD02"),
    ("E011", "EMP-011", "Adil", "Kulkarni", "POD03"),
    ("E012", "EMP-012", "Sana", "Joshi", "POD04"),
    ("E013", "EMP-013", "Rehan", "Sayed", "POD01"),
    ("E014", "EMP-014", "Mariam", "Nair", "POD02"),
    ("E015", "EMP-015", "Faiz", "Mehta", "POD03"),
    ("E016", "EMP-016", "Hiba", "Merchant", "POD01"),
    ("E017", "EMP-017", "Omar", "Choudhary", "POD01"),
    ("E018", "EMP-018", "Nida", "Bhat", "POD01"),
    ("E019", "EMP-019", "Irfan", "Malik", "POD01"),
    ("E020", "EMP-020", "Aisha", "Kapoor", "POD02"),
    ("E021", "EMP-021", "Kabir", "Sharma", "POD02"),
    ("E022", "EMP-022", "Noor", "Rao", "POD02"),
    ("E023", "EMP-023", "Danish", "Kazi", "POD02"),
    ("E024", "EMP-024", "Meera", "Iyer", "POD03"),
    ("E025", "EMP-025", "Yusuf", "Pathan", "POD03"),
    ("E026", "EMP-026", "Riya", "Banerjee", "POD03"),
    ("E027", "EMP-027", "Hamza", "Baig", "POD04"),
    ("E028", "EMP-028", "Anaya", "Menon", "POD04"),
    ("E029", "EMP-029", "Farhan", "Gill", "POD04"),
    ("E030", "EMP-030", "Ishita", "Bose", "POD04"),
]

# 15 SINGLE_PRIMARY (75%) + 5 MULTI_PRIMARY (25%)
BRANDS_DATA: List[Tuple[str, str, str, str, str]] = [
    ("B001", "BR-001", "Northstar", "SINGLE_PRIMARY", "Single dedicated primary resource; 6-day CS/ACC with holiday support"),
    ("B002", "BR-002", "UrbanCart", "SINGLE_PRIMARY", "Single dedicated primary resource; 6-day CS/ACC with holiday support"),
    ("B003", "BR-003", "BluePeak", "SINGLE_PRIMARY", "Single dedicated primary resource; 6-day CS/ACC with holiday support"),
    ("B004", "BR-004", "NovaStyle", "SINGLE_PRIMARY", "Single dedicated primary resource; Sunday and public holidays closed"),
    ("B005", "BR-005", "Everlane Demo", "SINGLE_PRIMARY", "Single dedicated primary resource; Sunday and public holidays closed"),
    ("B006", "BR-006", "PixelNest", "SINGLE_PRIMARY", "Single dedicated primary resource; Sunday and public holidays closed"),
    ("B007", "BR-007", "GreenBasket", "SINGLE_PRIMARY", "Single dedicated primary resource; Sunday and public holidays closed"),
    ("B008", "BR-008", "CloudNine", "SINGLE_PRIMARY", "Single dedicated primary resource; Sunday and public holidays closed"),
    ("B009", "BR-009", "Maple & Co", "SINGLE_PRIMARY", "Single dedicated primary resource; Sunday and public holidays closed"),
    ("B010", "BR-010", "BrightHome", "SINGLE_PRIMARY", "Single dedicated primary resource; Sunday and public holidays closed"),
    ("B011", "BR-011", "SwiftWear", "SINGLE_PRIMARY", "Single dedicated primary resource; 5-day Mon-Fri operations"),
    ("B012", "BR-012", "DailyNeeds", "SINGLE_PRIMARY", "Single dedicated primary resource; 5-day Mon-Fri operations"),
    ("B013", "BR-013", "AsterLiving", "SINGLE_PRIMARY", "Single dedicated primary resource; 5-day Mon-Fri operations"),
    ("B014", "BR-014", "MetroGoods", "SINGLE_PRIMARY", "Single dedicated primary resource; 5-day Mon-Fri operations"),
    ("B015", "BR-015", "PurePet", "SINGLE_PRIMARY", "Single dedicated primary resource; 5-day Mon-Fri operations"),
    ("B016", "BR-016", "CraftCorner", "MULTI_PRIMARY", "Multiple primary resources; 365-day CS/ACC, 6-day NDR, 5-day RET"),
    ("B017", "BR-017", "Myntra Demo", "MULTI_PRIMARY", "Multiple primary resources; 365-day CS, 6-day holiday-open ACC, 5-day NDR/RET"),
    ("B018", "BR-018", "Amazon Demo", "MULTI_PRIMARY", "Multiple primary resources; 7-day CS (closed holidays), 6-day ACC, 5-day NDR/RET"),
    ("B019", "BR-019", "Reebok Demo", "MULTI_PRIMARY", "Multiple primary resources; 7-day CS (closed holidays), 6-day ACC, 5-day NDR/RET"),
    ("B020", "BR-020", "H&M Demo", "MULTI_PRIMARY", "Multiple primary resources; 6-day CS/ACC & 5-day NDR/RET (closed Sundays & holidays)"),
]

PROCESSES_DATA: List[Tuple[str, str, str, str, float]] = [
    ("P001", "CS", "Customer Support", "Customer queries, complaints and support operations", 3.0),
    ("P002", "ACC", "Abandoned Cart Conversion", "Follow-up with customers who abandoned shopping carts", 1.0),
    ("P003", "NDR", "Non-Delivery Report", "Handling failed and delayed delivery cases", 1.0),
    ("P004", "RET", "Retention", "Customer retention and repeat-purchase operations", 1.0),
]

SHIFTS_DATA: List[Tuple[str, str, str, time, time, int]] = [
    ("SH001", "GENERAL", "General Shift", time(9, 0), time(18, 0), 60),
    ("SH002", "MORNING", "Morning Shift", time(8, 0), time(16, 0), 60),
    ("SH003", "EVENING", "Evening Shift", time(14, 0), time(22, 0), 60),
]

# Official 2026 Government of Maharashtra Gazette public holidays for region 'IN-MH'
# Notification No. PHD-1125/C.R.199/Japuk (29), dated December 5, 2025.
# Note: Two pairs share the same calendar date (May 1 and Aug 15); merged per UNIQUE(holiday_date, region_code).
OFFICIAL_MH_HOLIDAYS_2026: List[Tuple[str, date, str]] = [
    ("H001", date(2026, 1, 26), "Republic Day"),
    ("H002", date(2026, 2, 15), "Mahashivratri"),
    ("H003", date(2026, 2, 19), "Chhatrapati Shivaji Maharaj Jayanti"),
    ("H004", date(2026, 3, 3), "Holi (Second Day)"),
    ("H005", date(2026, 3, 19), "Gudhi Padwa"),
    ("H006", date(2026, 3, 21), "Ramzan-Id (Id-Ul-Fitra)"),
    ("H007", date(2026, 3, 26), "Ram Navami"),
    ("H008", date(2026, 3, 31), "Mahavir Janmakalyanak"),
    ("H009", date(2026, 4, 3), "Good Friday"),
    ("H010", date(2026, 4, 14), "Dr. Babasaheb Ambedkar Jayanti"),
    ("H011", date(2026, 5, 1), "Maharashtra Din / Buddha Pournima"),
    ("H012", date(2026, 5, 28), "Bakri ID (Id-Uz-Zuha)"),
    ("H013", date(2026, 6, 26), "Moharum"),
    ("H014", date(2026, 8, 15), "Independence Day / Parsi New Year (Shahenshahi)"),
    ("H015", date(2026, 8, 26), "Id-E-Milad"),
    ("H016", date(2026, 9, 14), "Ganesh Chaturthi"),
    ("H017", date(2026, 10, 2), "Mahatma Gandhi Jayanti"),
    ("H018", date(2026, 10, 20), "Dasara (Vijayadashmi)"),
    ("H019", date(2026, 11, 8), "Diwali Amavasya (Laxmi Pujan)"),
    ("H020", date(2026, 11, 10), "Diwali (Bali Pratipada)"),
    ("H021", date(2026, 11, 24), "Guru Nanak Jayanti"),
    ("H022", date(2026, 12, 25), "Christmas"),
]


# =============================================================================
# ASSIGNMENT & QUALIFICATION PLAN (108 PRIMARY, 0 BACKUP, 103 QUALIFICATIONS)
# =============================================================================

def build_assignment_plan() -> List[Tuple[str, str, str, str, int, str]]:
    """Return ordered list of (employee_id, brand_id, process_id, assignment_type, priority, notes)."""
    rows: List[Tuple[str, str, str, str, int, str]] = []

    # 15 single-resource brands -> 60 PRIMARY assignments
    for idx in range(1, 16):
        eid = f"E{idx:03d}"
        bid = f"B{idx:03d}"
        for pid in ("P001", "P002", "P003", "P004"):
            rows.append((eid, bid, pid, "PRIMARY", 1, "Dedicated single-resource brand primary assignment"))

    # 5 multi-resource brands -> 39 core PRIMARY assignments
    multi_core: List[Tuple[str, str, Sequence[str], str]] = [
        ("E016", "B016", ("P001", "P002", "P004"), "Core B016 specialist (CS, ACC, RET owner)"),
        ("E017", "B016", ("P001", "P002", "P003"), "Core B016 specialist (CS, ACC, NDR overlap)"),
        ("E018", "B016", ("P001", "P003"), "Core B016 specialist (CS, NDR owner)"),
        ("E019", "B017", ("P001", "P002"), "Core B017 specialist (CS, ACC owner)"),
        ("E020", "B017", ("P001", "P003", "P004"), "Core B017 specialist (CS, NDR, RET owner)"),
        ("E021", "B017", ("P001", "P002", "P003"), "Core B017 specialist (CS, ACC, NDR overlap)"),
        ("E022", "B018", ("P001", "P004"), "Core B018 specialist (CS, RET owner)"),
        ("E023", "B018", ("P001", "P002"), "Core B018 specialist (CS, ACC owner)"),
        ("E024", "B018", ("P001", "P002", "P003"), "Core B018 specialist (CS, ACC, NDR owner)"),
        ("E025", "B019", ("P001", "P003"), "Core B019 specialist (CS, NDR owner)"),
        ("E026", "B019", ("P001", "P002", "P004"), "Core B019 specialist (CS, ACC, RET owner)"),
        ("E027", "B019", ("P001", "P003", "P004"), "Core B019 specialist (CS, NDR, RET overlap)"),
        ("E028", "B020", ("P001", "P002"), "Core B020 specialist (CS, ACC owner)"),
        ("E029", "B020", ("P001", "P003", "P004"), "Core B020 specialist (CS, NDR, RET owner)"),
        ("E030", "B020", ("P001", "P002", "P004"), "Core B020 specialist (CS, ACC, RET overlap)"),
    ]
    for eid, bid, pids, note in multi_core:
        for pid in pids:
            rows.append((eid, bid, pid, "PRIMARY", 1, note))

    # 9 legitimate cross-brand PRIMARY assignments across multi-resource brands
    multi_cross: List[Tuple[str, str, str, str]] = [
        ("E019", "B016", "P001", "Cross-brand PRIMARY CS support (B017 -> B016)"),
        ("E017", "B017", "P002", "Cross-brand PRIMARY ACC support (B016 -> B017)"),
        ("E018", "B017", "P004", "Cross-brand PRIMARY RET support (B016 -> B017)"),
        ("E021", "B018", "P004", "Cross-brand PRIMARY RET support (B017 -> B018)"),
        ("E030", "B018", "P003", "Cross-brand PRIMARY NDR support (B020 -> B018)"),
        ("E022", "B019", "P001", "Cross-brand PRIMARY CS support (B018 -> B019)"),
        ("E023", "B019", "P002", "Cross-brand PRIMARY ACC support (B018 -> B019)"),
        ("E028", "B019", "P004", "Cross-brand PRIMARY RET support (B020 -> B019)"),
        ("E025", "B020", "P003", "Cross-brand PRIMARY NDR support (B019 -> B020)"),
    ]
    for eid, bid, pid, note in multi_cross:
        rows.append((eid, bid, pid, "PRIMARY", 2, note))

    return rows


def working_rule_spec(brand_id: str, process_id: str) -> Tuple[Tuple[bool, bool, bool, bool, bool, bool, bool], str]:
    """Return ((mon..sun), public_holiday_policy) matching approved operational diversity."""
    mon_fri = (True, True, True, True, True, False, False)
    mon_sat = (True, True, True, True, True, True, False)
    mon_sun = (True, True, True, True, True, True, True)

    if brand_id in ("B001", "B002", "B003"):
        return (mon_sat, "WORK") if process_id in ("P001", "P002") else (mon_fri, "CLOSED")
    if brand_id in ("B004", "B005", "B006", "B007", "B008", "B009", "B010"):
        return (mon_sat, "CLOSED") if process_id in ("P001", "P002") else (mon_fri, "CLOSED")
    if brand_id in ("B011", "B012", "B013", "B014", "B015"):
        return mon_fri, "CLOSED"
    if brand_id == "B016":
        if process_id in ("P001", "P002"):
            return mon_sun, "WORK"
        if process_id == "P003":
            return mon_sat, "WORK"
        return mon_fri, "CLOSED"
    if brand_id == "B017":
        if process_id == "P001":
            return mon_sun, "WORK"
        if process_id == "P002":
            return mon_sat, "WORK"
        return mon_fri, "CLOSED"
    if brand_id in ("B018", "B019"):
        if process_id == "P001":
            return mon_sun, "CLOSED"
        if process_id == "P002":
            return mon_sat, "CLOSED"
        return mon_fri, "CLOSED"
    if brand_id == "B020":
        return (mon_sat, "CLOSED") if process_id in ("P001", "P002") else (mon_fri, "CLOSED")
    raise ValueError(f"Unsupported brand_id: {brand_id}")


def weekly_off_spec(employee_id: str) -> Tuple[int, int, str, List[int]]:
    """Return (offs_per_week, max_offs_per_week, policy_type, fixed_weekdays)."""
    idx = int(employee_id[1:])
    if 1 <= idx <= 10:
        return 1, 1, "FIXED", [6]
    if 11 <= idx <= 15:
        return 2, 2, "FIXED", [5, 6]
    fixed_map: Dict[str, Tuple[int, int, str, List[int]]] = {
        "E016": (1, 1, "FIXED", [6]),
        "E017": (1, 1, "FIXED", [1]),
        "E019": (1, 1, "FIXED", [2]),
        "E020": (1, 1, "FIXED", [6]),
        "E022": (1, 1, "FIXED", [3]),
        "E023": (1, 1, "FIXED", [6]),
        "E025": (1, 1, "FIXED", [0]),
        "E026": (1, 1, "FIXED", [6]),
        "E028": (1, 1, "FIXED", [4]),
        "E029": (1, 1, "FIXED", [6]),
        "E030": (1, 2, "FLEXIBLE", []),
    }
    return fixed_map.get(employee_id, (1, 1, "FLEXIBLE", []))


# =============================================================================
# DATABASE SEEDING IMPLEMENTATION
# =============================================================================

def _verify_target_database(db: Session, expected_db_name: str) -> str:
    """Enforce hard safety checks so protected databases can never be touched."""
    current_db = str(db.execute(text("SELECT current_database();")).scalar_one())
    if current_db in PROTECTED_DATABASES:
        raise RuntimeError(
            f"SAFETY ABORT: Refusing to seed protected database '{current_db}'. "
            "Use an isolated development database such as 'datastraw_roster_v2_dev'."
        )
    if current_db != expected_db_name:
        raise RuntimeError(
            f"SAFETY ABORT: Connected database is '{current_db}', expected '{expected_db_name}'."
        )

    version_num = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1;")).scalar_one_or_none()
    if version_num != REQUIRED_ALEMBIC_REVISION:
        raise RuntimeError(
            f"Schema check failed: expected alembic_version='{REQUIRED_ALEMBIC_REVISION}', found '{version_num}'."
        )
    return current_db


def _upsert_all(db: Session, dev_password: str) -> Dict[str, int]:
    """Upsert all V2 dataset tables atomically in dependency order."""
    now_utc = datetime.now(timezone.utc)

    # 1. Pods (initially NULL lead_employee_id to respect circular FK with employees)
    for pod_id, pod_code, pod_name, _, desc in PODS_DATA:
        stmt = pg_insert(Pod).values(
            pod_id=pod_id,
            pod_code=pod_code,
            pod_name=pod_name,
            lead_employee_id=None,
            description=desc,
        ).on_conflict_do_update(
            index_elements=[Pod.pod_id],
            set_={
                "pod_code": pod_code,
                "pod_name": pod_name,
                "description": desc,
            },
        )
        db.execute(stmt)

    # 2. Employees
    for idx, (emp_id, emp_code, fname, lname, pod_id) in enumerate(EMPLOYEES_DATA, 1):
        email = f"{fname.lower()}.{lname.lower()}@example.com"
        stmt = pg_insert(Employee).values(
            employee_id=emp_id,
            employee_code=emp_code,
            first_name=fname,
            last_name=lname,
            email=email,
            pod_id=pod_id,
            employment_status="ACTIVE",
            employment_type="FULL_TIME",
            daily_capacity_hours=8.0,
            weekly_capacity_hours=48.0,
            hire_date=date(2025, 1, 6),
            notes="Synthetic V2 realistic sample employee",
        ).on_conflict_do_update(
            index_elements=[Employee.employee_id],
            set_={
                "employee_code": emp_code,
                "first_name": fname,
                "last_name": lname,
                "email": email,
                "pod_id": pod_id,
                "employment_status": "ACTIVE",
                "employment_type": "FULL_TIME",
                "daily_capacity_hours": 8.0,
                "weekly_capacity_hours": 48.0,
                "notes": "Synthetic V2 realistic sample employee",
            },
        )
        db.execute(stmt)

    # 3. Assign Pod Leads cleanly after employees exist
    for pod_id, _, _, lead_emp_id, _ in PODS_DATA:
        db.execute(
            text("UPDATE pods SET lead_employee_id = :lead WHERE pod_id = :pid"),
            {"lead": lead_emp_id, "pid": pod_id},
        )

    # 4. Brands, Processes, Shifts
    for brand_id, brand_code, brand_name, staffing_type, desc in BRANDS_DATA:
        db.execute(
            pg_insert(Brand).values(
                brand_id=brand_id,
                brand_code=brand_code,
                brand_name=brand_name,
                staffing_type=staffing_type,
                region_code="IN-MH",
                timezone="Asia/Kolkata",
                active=True,
                description=desc,
            ).on_conflict_do_update(
                index_elements=[Brand.brand_id],
                set_={
                    "brand_code": brand_code,
                    "brand_name": brand_name,
                    "staffing_type": staffing_type,
                    "region_code": "IN-MH",
                    "timezone": "Asia/Kolkata",
                    "active": True,
                    "description": desc,
                },
            )
        )

    for process_id, process_code, process_name, desc, default_hours in PROCESSES_DATA:
        db.execute(
            pg_insert(Process).values(
                process_id=process_id,
                process_code=process_code,
                process_name=process_name,
                description=desc,
                default_daily_hours=default_hours,
                active=True,
            ).on_conflict_do_update(
                index_elements=[Process.process_id],
                set_={
                    "process_code": process_code,
                    "process_name": process_name,
                    "description": desc,
                    "default_daily_hours": default_hours,
                    "active": True,
                },
            )
        )

    for shift_id, shift_code, shift_name, start_t, end_t, break_m in SHIFTS_DATA:
        db.execute(
            pg_insert(Shift).values(
                shift_id=shift_id,
                shift_code=shift_code,
                shift_name=shift_name,
                start_time=start_t,
                end_time=end_t,
                break_minutes=break_m,
                is_active=True,
            ).on_conflict_do_update(
                index_elements=[Shift.shift_id],
                set_={
                    "shift_code": shift_code,
                    "shift_name": shift_name,
                    "start_time": start_t,
                    "end_time": end_t,
                    "break_minutes": break_m,
                    "is_active": True,
                },
            )
        )

    # 5. Assignments (108 PRIMARY, 0 BACKUP) & Qualifications (103)
    assignment_rows = build_assignment_plan()
    target_asg_ids: List[str] = []
    qual_pairs: Dict[Tuple[str, str], str] = {}

    for idx, (emp_id, brand_id, proc_id, asg_type, prio, note) in enumerate(assignment_rows, 1):
        asg_id = f"ASG{idx:04d}"
        target_asg_ids.append(asg_id)
        db.execute(
            pg_insert(EmployeeAssignment).values(
                assignment_id=asg_id,
                employee_id=emp_id,
                brand_id=brand_id,
                process_id=proc_id,
                assignment_type=asg_type,
                priority=prio,
                valid_from=EFFECTIVE_START_DATE,
                valid_to=None,
                is_active=True,
                notes=note,
            ).on_conflict_do_update(
                index_elements=[EmployeeAssignment.assignment_id],
                set_={
                    "employee_id": emp_id,
                    "brand_id": brand_id,
                    "process_id": proc_id,
                    "assignment_type": asg_type,
                    "priority": prio,
                    "valid_from": EFFECTIVE_START_DATE,
                    "valid_to": None,
                    "is_active": True,
                    "notes": note,
                },
            )
        )
        qual_pairs[(emp_id, proc_id)] = "ADVANCED" if prio == 1 else "INTERMEDIATE"

    # Sort qualification pairs deterministically by (employee_id, process_id)
    sorted_quals = sorted(qual_pairs.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    target_qual_ids: List[str] = []
    for q_idx, ((emp_id, proc_id), prof) in enumerate(sorted_quals, 1):
        qual_id = f"Q{q_idx:04d}"
        target_qual_ids.append(qual_id)
        db.execute(
            pg_insert(EmployeeQualification).values(
                qualification_id=qual_id,
                employee_id=emp_id,
                process_id=proc_id,
                proficiency_level=prof,
                is_active=True,
                certified_on=date(2025, 2, 1),
            ).on_conflict_do_update(
                index_elements=[EmployeeQualification.qualification_id],
                set_={
                    "employee_id": emp_id,
                    "process_id": proc_id,
                    "proficiency_level": prof,
                    "is_active": True,
                    "certified_on": date(2025, 2, 1),
                },
            )
        )

    # 6. Process Working Rules (80) & Coverage Requirements (80)
    pwr_idx = 1
    cov_idx = 1
    for brand_id, _, _, staffing_type, _ in BRANDS_DATA:
        for proc_id, _, _, _, default_hours in PROCESSES_DATA:
            (mon, tue, wed, thu, fri, sat, sun), hol_pol = working_rule_spec(brand_id, proc_id)
            wr_id = f"PWR{pwr_idx:04d}"
            pwr_idx += 1
            db.execute(
                pg_insert(ProcessWorkingRule).values(
                    working_rule_id=wr_id,
                    brand_id=brand_id,
                    process_id=proc_id,
                    monday=mon,
                    tuesday=tue,
                    wednesday=wed,
                    thursday=thu,
                    friday=fri,
                    saturday=sat,
                    sunday=sun,
                    public_holiday_policy=hol_pol,
                    effective_from=EFFECTIVE_START_DATE,
                    effective_to=None,
                    is_active=True,
                ).on_conflict_do_update(
                    index_elements=[ProcessWorkingRule.working_rule_id],
                    set_={
                        "brand_id": brand_id,
                        "process_id": proc_id,
                        "monday": mon,
                        "tuesday": tue,
                        "wednesday": wed,
                        "thursday": thu,
                        "friday": fri,
                        "saturday": sat,
                        "sunday": sun,
                        "public_holiday_policy": hol_pol,
                        "effective_from": EFFECTIVE_START_DATE,
                        "effective_to": None,
                        "is_active": True,
                    },
                )
            )

            min_staff = 2 if (staffing_type == "MULTI_PRIMARY" and proc_id == "P001") else 1
            max_staff = 3 if (staffing_type == "MULTI_PRIMARY" and proc_id == "P001") else 1
            cov_id = f"COV{cov_idx:04d}"
            cov_idx += 1
            db.execute(
                pg_insert(CoverageRequirement).values(
                    coverage_requirement_id=cov_id,
                    brand_id=brand_id,
                    process_id=proc_id,
                    minimum_staff=min_staff,
                    maximum_staff=max_staff,
                    required_hours_per_employee=default_hours,
                    effective_from=EFFECTIVE_START_DATE,
                    effective_to=None,
                    is_active=True,
                ).on_conflict_do_update(
                    index_elements=[CoverageRequirement.coverage_requirement_id],
                    set_={
                        "brand_id": brand_id,
                        "process_id": proc_id,
                        "minimum_staff": min_staff,
                        "maximum_staff": max_staff,
                        "required_hours_per_employee": default_hours,
                        "effective_from": EFFECTIVE_START_DATE,
                        "effective_to": None,
                        "is_active": True,
                    },
                )
            )

    # 7. Global Scheduling Defaults (singleton id=1)
    db.execute(
        pg_insert(SchedulingDefault).values(
            default_id=1,
            default_min_offs_per_week=1,
            default_max_offs_per_week=2,
            default_weekly_off_policy_type="FLEXIBLE",
        ).on_conflict_do_update(
            index_elements=[SchedulingDefault.default_id],
            set_={
                "default_min_offs_per_week": 1,
                "default_max_offs_per_week": 2,
                "default_weekly_off_policy_type": "FLEXIBLE",
            },
        )
    )

    # 8. Employee Capacity (30) & Weekly-Off Policies (30) + Fixed Days
    for idx, (emp_id, *_rest) in enumerate(EMPLOYEES_DATA, 1):
        cap_id = f"CAP{idx:03d}"
        db.execute(
            pg_insert(EmployeeCapacity).values(
                capacity_id=cap_id,
                employee_id=emp_id,
                max_hours_per_day=8.0,
                max_hours_per_week=48.0,
                min_rest_hours_between_shifts=11.0,
                effective_from=EFFECTIVE_START_DATE,
                effective_to=None,
            ).on_conflict_do_update(
                index_elements=[EmployeeCapacity.capacity_id],
                set_={
                    "employee_id": emp_id,
                    "max_hours_per_day": 8.0,
                    "max_hours_per_week": 48.0,
                    "min_rest_hours_between_shifts": 11.0,
                    "effective_from": EFFECTIVE_START_DATE,
                    "effective_to": None,
                },
            )
        )

        wop_id = f"WOP{idx:03d}"
        offs_min, offs_max, ptype, fixed_days = weekly_off_spec(emp_id)
        db.execute(
            pg_insert(WeeklyOffPolicy).values(
                weekly_off_policy_id=wop_id,
                employee_id=emp_id,
                offs_per_week=offs_min,
                max_offs_per_week=offs_max,
                policy_type=ptype,
                effective_from=EFFECTIVE_START_DATE,
                effective_to=None,
                is_active=True,
            ).on_conflict_do_update(
                index_elements=[WeeklyOffPolicy.weekly_off_policy_id],
                set_={
                    "employee_id": emp_id,
                    "offs_per_week": offs_min,
                    "max_offs_per_week": offs_max,
                    "policy_type": ptype,
                    "effective_from": EFFECTIVE_START_DATE,
                    "effective_to": None,
                    "is_active": True,
                },
            )
        )
        # Keep policy days synchronized idempotently
        if fixed_days:
            db.execute(
                text(
                    "DELETE FROM weekly_off_policy_days "
                    "WHERE weekly_off_policy_id = :wid AND NOT (weekday = ANY(:days))"
                ),
                {"wid": wop_id, "days": fixed_days},
            )
            for wd in fixed_days:
                db.execute(
                    pg_insert(WeeklyOffPolicyDay).values(
                        weekly_off_policy_id=wop_id,
                        weekday=wd,
                    ).on_conflict_do_nothing(
                        index_elements=["weekly_off_policy_id", "weekday"]
                    )
                )
        else:
            db.execute(
                text("DELETE FROM weekly_off_policy_days WHERE weekly_off_policy_id = :wid"),
                {"wid": wop_id},
            )

    # 9. Employee Preferences (soft constraints, including ranked fallback groups)
    pref_rows: List[Tuple[str, str, str, Optional[int], Optional[date], Optional[str], Optional[str], int, int]] = []
    pref_idx = 1
    for emp_id, w1, w2 in [("E018", 5, 3), ("E021", 5, 1), ("E024", 4, 2), ("E027", 5, 2), ("E030", 5, 3)]:
        grp = f"PG-{emp_id}-OFF"
        pref_rows.append((f"PRF{pref_idx:03d}", emp_id, "PREFERRED_OFF", w1, None, None, grp, 1, 15))
        pref_idx += 1
        pref_rows.append((f"PRF{pref_idx:03d}", emp_id, "PREFERRED_OFF", w2, None, None, grp, 2, 8))
        pref_idx += 1
    for emp_id in ("E001", "E007", "E012", "E016", "E020", "E026"):
        pref_rows.append((f"PRF{pref_idx:03d}", emp_id, "PREFERRED_SHIFT", None, None, "SH001", None, 1, 6))
        pref_idx += 1

    for pid, emp_id, ptype, wd, spec_d, sh_id, grp, rank, wt in pref_rows:
        db.execute(
            pg_insert(EmployeePreference).values(
                preference_id=pid,
                employee_id=emp_id,
                preference_type=ptype,
                weekday=wd,
                specific_date=spec_d,
                preferred_shift_id=sh_id,
                preference_group_id=grp,
                preference_rank=rank,
                weight=wt,
                is_active=True,
            ).on_conflict_do_update(
                index_elements=[EmployeePreference.preference_id],
                set_={
                    "employee_id": emp_id,
                    "preference_type": ptype,
                    "weekday": wd,
                    "specific_date": spec_d,
                    "preferred_shift_id": sh_id,
                    "preference_group_id": grp,
                    "preference_rank": rank,
                    "weight": wt,
                    "is_active": True,
                },
            )
        )

    # 10. Official Maharashtra 2026 Public Holidays (22 unique IN-MH dates)
    for hol_id, hol_date, hol_name in OFFICIAL_MH_HOLIDAYS_2026:
        db.execute(
            pg_insert(PublicHoliday).values(
                holiday_id=hol_id,
                holiday_name=hol_name,
                holiday_date=hol_date,
                region_code="IN-MH",
                is_active=True,
            ).on_conflict_do_update(
                index_elements=[PublicHoliday.holiday_id],
                set_={
                    "holiday_name": hol_name,
                    "holiday_date": hol_date,
                    "region_code": "IN-MH",
                    "is_active": True,
                },
            )
        )

    # 11. Application RBAC users for dev/testing
    pw_hash = hash_password(dev_password)
    users_spec = [
        ("admin", "admin@example.com", "ADMIN", None),
        ("ops_manager", "ops.manager@example.com", "OPERATIONS_MANAGER", None),
        ("pod_lead", "pod.lead@example.com", "POD_LEAD", "E001"),
    ]
    user_ids: Dict[str, int] = {}
    for uname, uemail, urole, uemp in users_spec:
        existing_uid = db.execute(
            text("SELECT user_id FROM app_users WHERE LOWER(username) = LOWER(:u)"),
            {"u": uname},
        ).scalar_one_or_none()
        if existing_uid is None:
            res = db.execute(
                text(
                    "INSERT INTO app_users (username, email, hashed_password, role, employee_id, is_active) "
                    "VALUES (:u, :e, :p, :r, :emp, TRUE) RETURNING user_id"
                ),
                {"u": uname, "e": uemail, "p": pw_hash, "r": urole, "emp": uemp},
            )
            user_ids[uname] = int(res.scalar_one())
        else:
            db.execute(
                text(
                    "UPDATE app_users SET email = :e, hashed_password = :p, role = :r, "
                    "employee_id = :emp, is_active = TRUE WHERE user_id = :uid"
                ),
                {"e": uemail, "p": pw_hash, "r": urole, "emp": uemp, "uid": existing_uid},
            )
            user_ids[uname] = int(existing_uid)

    ops_uid = user_ids["ops_manager"]

    # 12. Leave Requests, Comp-Offs, Availability Overrides
    leave_rows = [
        ("LR001", "E017", date(2026, 12, 16), date(2026, 12, 17), "PLANNED", "APPROVED", "Multi-resource brand planned leave absorbed by teammates", date(2026, 11, 20), "E001", ops_uid, now_utc, "ops_manager (OPERATIONS_MANAGER)"),
        ("LR002", "E027", date(2026, 12, 22), date(2026, 12, 22), "PLANNED", "APPROVED", "Multi-resource brand planned leave absorbed by teammates", date(2026, 11, 25), "E004", ops_uid, now_utc, "ops_manager (OPERATIONS_MANAGER)"),
        ("LR003", "E006", date(2026, 12, 17), date(2026, 12, 17), "PLANNED", "PENDING", "Pending single-resource leave for post-generation conflict demo", date(2026, 11, 28), None, None, None, None),
        ("LR004", "E013", date(2026, 9, 22), date(2026, 9, 22), "PLANNED", "REJECTED", "Historical rejected request for audit trail", date(2026, 9, 10), "E001", ops_uid, now_utc, "ops_manager (OPERATIONS_MANAGER)"),
    ]
    for lr_id, eid, sd, ed, ltype, status, reason, req_at, app_by, app_uid, dec_at, snap in leave_rows:
        db.execute(
            pg_insert(LeaveRequest).values(
                leave_request_id=lr_id,
                employee_id=eid,
                start_date=sd,
                end_date=ed,
                leave_type=ltype,
                status=status,
                reason=reason,
                requested_at=req_at,
                approved_by=app_by,
                approved_by_user_id=app_uid,
                decided_at=dec_at,
                approver_snapshot=snap,
            ).on_conflict_do_update(
                index_elements=[LeaveRequest.leave_request_id],
                set_={
                    "employee_id": eid,
                    "start_date": sd,
                    "end_date": ed,
                    "leave_type": ltype,
                    "status": status,
                    "reason": reason,
                    "requested_at": req_at,
                    "approved_by": app_by,
                    "approved_by_user_id": app_uid,
                    "decided_at": dec_at,
                    "approver_snapshot": snap,
                },
            )
        )

    compoff_rows = [
        ("CO001", "E023", date(2026, 12, 18), date(2026, 11, 29), "APPROVED", "E002", "Approved comp-off for Sunday coverage", ops_uid, now_utc, "ops_manager (OPERATIONS_MANAGER)"),
        ("CO002", "E028", date(2026, 12, 21), date(2026, 12, 12), "APPROVED", "E004", "Approved comp-off for weekend escalation", ops_uid, now_utc, "ops_manager (OPERATIONS_MANAGER)"),
        ("CO003", "E002", date(2026, 12, 28), date(2026, 12, 25), "PENDING", None, "Pending comp-off request for Christmas holiday work", None, None, None),
    ]
    for co_id, eid, cdate, edate, status, app_by, reason, app_uid, dec_at, snap in compoff_rows:
        db.execute(
            pg_insert(CompOff).values(
                comp_off_id=co_id,
                employee_id=eid,
                comp_off_date=cdate,
                earned_date=edate,
                status=status,
                approved_by=app_by,
                reason=reason,
                approved_by_user_id=app_uid,
                decided_at=dec_at,
                approver_snapshot=snap,
            ).on_conflict_do_update(
                index_elements=[CompOff.comp_off_id],
                set_={
                    "employee_id": eid,
                    "comp_off_date": cdate,
                    "earned_date": edate,
                    "status": status,
                    "approved_by": app_by,
                    "reason": reason,
                    "approved_by_user_id": app_uid,
                    "decided_at": dec_at,
                    "approver_snapshot": snap,
                },
            )
        )

    avail_rows = [
        ("AV001", "E021", date(2026, 12, 11), "UNAVAILABLE", "Quarterly compliance training", "MANAGER"),
        ("AV002", "E030", date(2026, 12, 29), "UNAVAILABLE", "Half-yearly calibration workshop", "MANAGER"),
    ]
    for av_id, eid, adate, astatus, reason, src in avail_rows:
        db.execute(
            pg_insert(EmployeeAvailability).values(
                availability_id=av_id,
                employee_id=eid,
                availability_date=adate,
                availability_status=astatus,
                reason=reason,
                source=src,
            ).on_conflict_do_update(
                index_elements=[EmployeeAvailability.availability_id],
                set_={
                    "employee_id": eid,
                    "availability_date": adate,
                    "availability_status": astatus,
                    "reason": reason,
                    "source": src,
                },
            )
        )

    return {
        "pods": len(PODS_DATA),
        "employees": len(EMPLOYEES_DATA),
        "brands": len(BRANDS_DATA),
        "processes": len(PROCESSES_DATA),
        "shifts": len(SHIFTS_DATA),
        "assignments": len(target_asg_ids),
        "qualifications": len(target_qual_ids),
        "working_rules": pwr_idx - 1,
        "coverage_requirements": cov_idx - 1,
        "weekly_off_policies": len(EMPLOYEES_DATA),
        "preferences": len(pref_rows),
        "public_holidays": len(OFFICIAL_MH_HOLIDAYS_2026),
        "leave_requests": len(leave_rows),
        "comp_offs": len(compoff_rows),
        "employee_availability": len(avail_rows),
        "app_users": len(users_spec),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Idempotently seed DataStraw V2 development dataset.")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("SEED_V2_DATABASE_URL") or os.environ.get("DATABASE_URL"),
        help="Explicit PostgreSQL SQLAlchemy URL targeting datastraw_roster_v2_dev.",
    )
    parser.add_argument(
        "--expected-db",
        default=DEFAULT_DEV_DATABASE,
        help=f"Expected target database name (default: {DEFAULT_DEV_DATABASE}).",
    )
    parser.add_argument(
        "--dev-password",
        default=os.environ.get("SEED_V2_DEV_PASSWORD", "DataStrawDev@2026"),
        help="Dev RBAC user password for seeded app_users rows.",
    )
    args = parser.parse_args()

    if not args.database_url:
        raise RuntimeError(
            "Explicit --database-url or SEED_V2_DATABASE_URL / DATABASE_URL is required."
        )
    if args.expected_db in PROTECTED_DATABASES:
        raise RuntimeError(f"SAFETY ABORT: '{args.expected_db}' is a protected database.")

    engine = create_engine(args.database_url, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            with session.begin():
                db_name = _verify_target_database(session, args.expected_db)
                counts = _upsert_all(session, args.dev_password)
        print(f"Successfully seeded '{db_name}' cleanly (transactional, idempotent).")
        for key, val in counts.items():
            print(f"  {key}: {val}")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
