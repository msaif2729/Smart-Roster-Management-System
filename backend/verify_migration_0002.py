from app.db.session import SessionLocal
from sqlalchemy import text

db = SessionLocal()

print("=== LEAVE_REQUESTS COLUMNS ===")
for r in db.execute(text("""
    SELECT column_name, data_type, is_nullable 
    FROM information_schema.columns 
    WHERE table_name = 'leave_requests'
    ORDER BY ordinal_position
""")).fetchall():
    print(" ", r)

print("\n=== COMP_OFFS COLUMNS ===")
for r in db.execute(text("""
    SELECT column_name, data_type, is_nullable 
    FROM information_schema.columns 
    WHERE table_name = 'comp_offs'
    ORDER BY ordinal_position
""")).fetchall():
    print(" ", r)

print("\n=== FOREIGN KEYS & DELETE RULES ===")
for r in db.execute(text("""
    SELECT tc.table_name, tc.constraint_name, kcu.column_name, ccu.table_name AS foreign_table, ccu.column_name AS foreign_column, rc.delete_rule
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name
    JOIN information_schema.constraint_column_usage ccu ON ccu.constraint_name = tc.constraint_name
    JOIN information_schema.referential_constraints rc ON rc.constraint_name = tc.constraint_name
    WHERE tc.table_name IN ('leave_requests', 'comp_offs')
    ORDER BY tc.table_name, kcu.column_name
""")).fetchall():
    print(" ", r)

print("\n=== EXISTING ROW PRESERVATION ===")
lr_rows = db.execute(text("SELECT leave_request_id, employee_id, status, approved_by, approved_by_user_id, decided_at, approver_snapshot FROM leave_requests ORDER BY leave_request_id")).fetchall()
print(f"Leave requests ({len(lr_rows)} rows):")
for r in lr_rows:
    print(" ", r)

co_rows = db.execute(text("SELECT comp_off_id, employee_id, status, approved_by, approved_by_user_id, decided_at, approver_snapshot FROM comp_offs ORDER BY comp_off_id")).fetchall()
print(f"Comp-offs ({len(co_rows)} rows):")
for r in co_rows:
    print(" ", r)

db.close()

