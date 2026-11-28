"""add roster_replacement_off_obligations table and backfill from roster_runs.notes

Revision ID: 0006_add_replacement_offs
Revises: 0005_allow_temporary_role
Create Date: 2026-11-26

"""
from datetime import date
import json
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0006_add_replacement_offs'
down_revision: Union[str, None] = '0005_allow_temporary_role'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _parse_date(val):
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val)
        except ValueError:
            return None
    return None


def upgrade() -> None:
    """Create authoritative roster_replacement_off_obligations table and idempotently backfill notes JSON."""
    op.create_table(
        'roster_replacement_off_obligations',
        sa.Column('obligation_id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('origin_roster_run_id', sa.BigInteger(), nullable=False),
        sa.Column('roster_run_id', sa.BigInteger(), nullable=False),
        sa.Column('employee_id', sa.String(length=20), nullable=False),
        sa.Column('holiday_date', sa.Date(), nullable=False),
        sa.Column('holiday_id', sa.String(length=20), nullable=True),
        sa.Column('holiday_name', sa.String(length=120), nullable=True),
        sa.Column(
            'source_reason',
            sa.String(length=60),
            server_default='PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF',
            nullable=False,
        ),
        sa.Column(
            'status',
            sa.String(length=30),
            server_default='PENDING_MANAGER_SELECTION',
            nullable=False,
        ),
        sa.Column('is_carried_over', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('requires_carry_forward_review', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('selected_replacement_date', sa.Date(), nullable=True),
        sa.Column('resolved_by_user_id', sa.BigInteger(), nullable=True),
        sa.Column('resolved_by_employee_id', sa.String(length=20), nullable=True),
        sa.Column('resolver_snapshot', sa.String(length=100), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resolution_notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING_MANAGER_SELECTION', 'RESOLVED')",
            name='ck_rep_off_status',
        ),
        sa.CheckConstraint(
            "(status = 'PENDING_MANAGER_SELECTION' AND selected_replacement_date IS NULL) "
            "OR (status = 'RESOLVED' AND selected_replacement_date IS NOT NULL)",
            name='ck_rep_off_resolution_pair',
        ),
        sa.ForeignKeyConstraint(['origin_roster_run_id'], ['roster_runs.roster_run_id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['roster_run_id'], ['roster_runs.roster_run_id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['employee_id'], ['employees.employee_id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['holiday_id'], ['public_holidays.holiday_id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['resolved_by_user_id'], ['app_users.user_id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['resolved_by_employee_id'], ['employees.employee_id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('obligation_id'),
        sa.UniqueConstraint('origin_roster_run_id', 'employee_id', 'holiday_date', name='uq_rep_off_origin_emp_holiday'),
        sa.UniqueConstraint('roster_run_id', 'employee_id', 'holiday_date', name='uq_rep_off_run_emp_holiday'),
    )
    op.create_index('ix_rep_off_run_status', 'roster_replacement_off_obligations', ['roster_run_id', 'status'])
    op.create_index('ix_rep_off_emp_status', 'roster_replacement_off_obligations', ['employee_id', 'status'])
    op.create_index('ix_rep_off_origin_run', 'roster_replacement_off_obligations', ['origin_roster_run_id'])
    op.execute("""
        CREATE UNIQUE INDEX uq_rep_off_run_emp_selected_date
        ON roster_replacement_off_obligations (roster_run_id, employee_id, selected_replacement_date)
        WHERE selected_replacement_date IS NOT NULL;
    """)

    # Idempotent backfill of any existing `roster_runs.notes["replacement_off_requirements"]`
    _backfill_from_notes(op.get_bind())


def _backfill_from_notes(bind) -> None:
    """Idempotently backfill existing replacement_off_requirements JSON into DB rows."""
    known_emps = {r[0] for r in bind.execute(sa.text("SELECT employee_id FROM employees")).fetchall()}
    known_hols = {r[0] for r in bind.execute(sa.text("SELECT holiday_id FROM public_holidays")).fetchall()}
    runs = bind.execute(
        sa.text(
            "SELECT roster_run_id, status, notes FROM roster_runs "
            "ORDER BY created_at ASC, roster_run_id ASC"
        )
    ).fetchall()

    for run_id, run_status, raw_notes in runs:
        if run_status not in ('OPTIMAL', 'FEASIBLE', 'PUBLISHED', 'SUPERSEDED', 'DRAFT'):
            continue
        if not raw_notes:
            continue
        try:
            parsed = json.loads(raw_notes)
        except Exception:
            continue
        if not isinstance(parsed, dict):
            continue
        reqs = parsed.get('replacement_off_requirements')
        if not isinstance(reqs, list):
            continue

        for req in reqs:
            if not isinstance(req, dict):
                continue
            emp_id = req.get('employee_id')
            h_date = _parse_date(req.get('holiday_date'))
            if not emp_id or emp_id not in known_emps or h_date is None:
                continue
            h_id = req.get('holiday_id') if req.get('holiday_id') in known_hols else None
            h_name = (str(req.get('holiday_name'))[:120] if req.get('holiday_name') else None)
            src_reason = str(req.get('reason') or 'PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF')[:60]
            is_carried = bool(req.get('is_carried_over', False))
            req_cf_review = bool(req.get('requires_carry_forward_review', False))

            # Preserve single authoritative row when carried over from an earlier open obligation
            existing_open = bind.execute(
                sa.text(
                    "SELECT obligation_id FROM roster_replacement_off_obligations "
                    "WHERE employee_id = :emp AND holiday_date = :hdate "
                    "  AND status = 'PENDING_MANAGER_SELECTION' "
                    "ORDER BY obligation_id ASC LIMIT 1"
                ),
                {"emp": emp_id, "hdate": h_date},
            ).scalar()

            if existing_open is not None:
                if is_carried:
                    bind.execute(
                        sa.text(
                            "UPDATE roster_replacement_off_obligations "
                            "SET roster_run_id = :rid, is_carried_over = true, "
                            "    requires_carry_forward_review = :rcr "
                            "WHERE obligation_id = :oid"
                        ),
                        {"rid": run_id, "rcr": req_cf_review, "oid": existing_open},
                    )
                continue

            bind.execute(
                sa.text(
                    "INSERT INTO roster_replacement_off_obligations "
                    "(origin_roster_run_id, roster_run_id, employee_id, holiday_date, holiday_id, "
                    " holiday_name, source_reason, status, is_carried_over, requires_carry_forward_review) "
                    "VALUES (:orid, :rid, :emp, :hdate, :hid, :hname, :reason, 'PENDING_MANAGER_SELECTION', :ic, :rcr) "
                    "ON CONFLICT DO NOTHING"
                ),
                {
                    "orid": run_id,
                    "rid": run_id,
                    "emp": emp_id,
                    "hdate": h_date,
                    "hid": h_id,
                    "hname": h_name,
                    "reason": src_reason,
                    "ic": is_carried,
                    "rcr": req_cf_review,
                },
            )


def downgrade() -> None:
    """Safely revert migration 0006 only if no obligation records exist."""
    bind = op.get_bind()
    cnt = bind.execute(sa.text("SELECT COUNT(*) FROM roster_replacement_off_obligations")).scalar()
    if cnt > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0006: Found {cnt} record(s) in "
            "roster_replacement_off_obligations. Dropping table would lose obligation history."
        )
    op.execute("DROP INDEX IF EXISTS uq_rep_off_run_emp_selected_date")
    op.drop_index('ix_rep_off_origin_run', table_name='roster_replacement_off_obligations')
    op.drop_index('ix_rep_off_emp_status', table_name='roster_replacement_off_obligations')
    op.drop_index('ix_rep_off_run_status', table_name='roster_replacement_off_obligations')
    op.drop_table('roster_replacement_off_obligations')
