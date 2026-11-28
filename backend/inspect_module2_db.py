import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

import json
from sqlalchemy import text
from app.db.session import SessionLocal

def inspect_module2():
    db = SessionLocal()
    tables = [
        "process_working_rules",
        "coverage_requirements",
        "public_holidays",
        "weekly_off_policies",
        "weekly_off_policy_days",
        "employee_preferences",
        "leave_requests",
        "employee_availability",
        "comp_offs",
        "shifts",
        "employee_capacity"
    ]
    
    print("=" * 80)
    print("MODULE 2 POSTGRESQL DATABASE INSPECTION")
    print("=" * 80)

    for table in tables:
        print(f"\n--- TABLE: {table} ---")
        # Columns, types, nullability, defaults
        cols = db.execute(text(f"""
            SELECT column_name, data_type, character_maximum_length, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = '{table}'
            ORDER BY ordinal_position
        """)).fetchall()
        print("COLUMNS:")
        for c in cols:
            max_len = f"({c[2]})" if c[2] else ""
            print(f"  - {c[0]:<30} {c[1]}{max_len:<15} Nullable={c[3]:<4} Default={c[4]}")
            
        # Primary Key & Constraints
        pk_cons = db.execute(text(f"""
            SELECT conname, contype, pg_get_constraintdef(c.oid)
            FROM pg_constraint c
            JOIN pg_class t ON c.conrelid = t.oid
            JOIN pg_namespace n ON t.relnamespace = n.oid
            WHERE t.relname = '{table}' AND n.nspname = 'public'
        """)).fetchall()
        print("CONSTRAINTS:")
        for con in pk_cons:
            print(f"  [{con[1]}] {con[0]}: {con[2]}")

        # Row count
        count = db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
        print(f"ROW COUNT: {count}")

        # Sample rows (first 3)
        samples = db.execute(text(f"SELECT * FROM {table} LIMIT 3")).fetchall()
        print("SAMPLE ROWS:")
        for s in samples:
            print(f"  {dict(s._mapping)}")

    db.close()

if __name__ == "__main__":
    inspect_module2()

