import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import text
from app.db.session import SessionLocal

def check_db():
    db = SessionLocal()
    tables = [
        "employees", "pods", "brands", "processes",
        "employee_assignments", "employee_qualifications",
        "process_working_rules", "coverage_requirements",
        "weekly_off_policies", "weekly_off_policy_days",
        "employee_preferences", "public_holidays",
        "employee_availability", "leave_requests",
        "comp_offs", "shifts", "employee_capacity",
        "roster_runs", "roster_assignments",
        "roster_conflicts", "roster_approvals",
        "roster_change_logs", "app_users"
    ]
    baseline = {
        "employees": 30, "pods": 4, "brands": 20, "processes": 4,
        "employee_assignments": 168, "employee_qualifications": 96,
        "process_working_rules": 80, "coverage_requirements": 80,
        "weekly_off_policies": 30, "weekly_off_policy_days": 0,
        "employee_preferences": 30, "public_holidays": 3,
        "employee_availability": 2, "leave_requests": 3,
        "comp_offs": 1, "shifts": 3, "employee_capacity": 30,
        "roster_runs": 0, "roster_assignments": 0,
        "roster_conflicts": 0, "roster_approvals": 0,
        "roster_change_logs": 0, "app_users": 3
    }

    print("=" * 60)
    print(f"{'TABLE NAME':<26} {'CURRENT':<10} {'BASELINE':<10} {'STATUS'}")
    print("=" * 60)
    all_match = True
    for t in tables:
        cnt = db.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
        base = baseline.get(t, -1)
        match = "MATCH" if cnt == base else f"MISMATCH ({cnt} vs {base})"
        if cnt != base:
            all_match = False
        print(f"{t:<26} {cnt:<10} {base:<10} {match}")
    print("=" * 60)
    print(f"Overall Database Baseline Verification: {'ALL MATCH' if all_match else 'FAILED'}")
    db.close()
    return all_match

if __name__ == "__main__":
    check_db()
