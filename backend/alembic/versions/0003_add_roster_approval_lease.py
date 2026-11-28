"""add roster approval user reference, execution lease fencing, and roster_day_schedules

Revision ID: 0003_add_roster_approval_lease
Revises: 0002_add_approved_by_user_id
Create Date: 2026-11-23

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0003_add_roster_approval_lease'
down_revision: Union[str, None] = '0002_add_approved_by_user_id'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # -------------------------------------------------------------------------
    # 1. ROSTER_DAY_SCHEDULES: Canonical daily schedule status table
    # -------------------------------------------------------------------------
    op.create_table(
        'roster_day_schedules',
        sa.Column('day_schedule_id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('roster_run_id', sa.BigInteger(), nullable=False),
        sa.Column('employee_id', sa.String(length=20), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('shift_id', sa.String(length=20), nullable=True),
        sa.Column('assigned_hours', sa.Numeric(precision=5, scale=2), server_default='0.00', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "status IN ('WORK', 'WEEKLY_OFF', 'LEAVE', 'COMP_OFF', 'HOLIDAY', 'UNAVAILABLE', 'UNSCHEDULED')",
            name='ck_roster_day_schedules_status'
        ),
        sa.ForeignKeyConstraint(['employee_id'], ['employees.employee_id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['roster_run_id'], ['roster_runs.roster_run_id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['shift_id'], ['shifts.shift_id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('day_schedule_id'),
        sa.UniqueConstraint('roster_run_id', 'employee_id', 'work_date', name='uq_roster_day_schedules_emp_date')
    )
    op.create_index('ix_roster_day_schedules_run_id', 'roster_day_schedules', ['roster_run_id'])
    op.create_index('ix_roster_day_schedules_emp_date', 'roster_day_schedules', ['employee_id', 'work_date'])

    # -------------------------------------------------------------------------
    # 2. ROSTER_RUNS: Add created_by_user_id and execution worker lease columns
    # -------------------------------------------------------------------------
    op.add_column('roster_runs', sa.Column('created_by_user_id', sa.BigInteger(), nullable=True))
    op.add_column('roster_runs', sa.Column('lease_token', sa.String(length=64), nullable=True))
    op.add_column('roster_runs', sa.Column('lease_owner_id', sa.String(length=64), nullable=True))
    op.add_column('roster_runs', sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('roster_runs', sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('roster_runs', sa.Column('execution_attempt_id', sa.Integer(), server_default='0', nullable=True))

    op.create_foreign_key(
        'fk_roster_runs_created_user',
        'roster_runs',
        'app_users',
        ['created_by_user_id'],
        ['user_id'],
        ondelete='SET NULL'
    )
    op.create_index('ix_roster_runs_created_user_id', 'roster_runs', ['created_by_user_id'])
    op.create_index('ix_roster_runs_lease_token', 'roster_runs', ['lease_token'])

    # -------------------------------------------------------------------------
    # 3. ROSTER_APPROVALS: Add user approval, snapshot, and flexible uniqueness
    # -------------------------------------------------------------------------
    op.add_column('roster_approvals', sa.Column('approver_user_id', sa.BigInteger(), nullable=True))
    op.add_column('roster_approvals', sa.Column('approver_snapshot', sa.String(length=100), nullable=True))

    op.create_foreign_key(
        'fk_roster_approvals_user_id',
        'roster_approvals',
        'app_users',
        ['approver_user_id'],
        ['user_id'],
        ondelete='RESTRICT'
    )
    op.create_index('ix_roster_approvals_user_id', 'roster_approvals', ['approver_user_id'])

    # Make approver_employee_id nullable to support user-based approvers
    op.alter_column('roster_approvals', 'approver_employee_id', existing_type=sa.String(length=20), nullable=True)

    # Drop legacy unique constraint and replace with partial unique indexes for nullable approvers
    op.drop_constraint('roster_approvals_roster_run_id_approver_employee_id_approva_key', 'roster_approvals', type_='unique')

    op.execute("""
        CREATE UNIQUE INDEX uq_roster_approvals_run_emp_role 
        ON roster_approvals (roster_run_id, approver_employee_id, approval_role) 
        WHERE approver_employee_id IS NOT NULL;
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_roster_approvals_run_user_role 
        ON roster_approvals (roster_run_id, approver_user_id, approval_role) 
        WHERE approver_user_id IS NOT NULL;
    """)

    op.create_check_constraint(
        'ck_roster_approvals_has_approver',
        'roster_approvals',
        "(approver_user_id IS NOT NULL) OR (approver_employee_id IS NOT NULL)"
    )

    # -------------------------------------------------------------------------
    # 4. ROSTER_CHANGE_LOGS: Add changed_by_user_id and changer_snapshot
    # -------------------------------------------------------------------------
    op.add_column('roster_change_logs', sa.Column('changed_by_user_id', sa.BigInteger(), nullable=True))
    op.add_column('roster_change_logs', sa.Column('changer_snapshot', sa.String(length=100), nullable=True))

    op.create_foreign_key(
        'fk_roster_logs_changed_user',
        'roster_change_logs',
        'app_users',
        ['changed_by_user_id'],
        ['user_id'],
        ondelete='SET NULL'
    )
    op.create_index('ix_roster_change_logs_user_id', 'roster_change_logs', ['changed_by_user_id'])


def downgrade() -> None:
    bind = op.get_bind()

    # 1. Safeguard roster_day_schedules (Draft, Generating, Published schedules)
    sched_count = bind.execute(sa.text("SELECT COUNT(*) FROM roster_day_schedules;")).scalar()
    if sched_count > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0003: Found {sched_count} schedule records in roster_day_schedules. "
            "Reverting migration would permanently drop the entire roster_day_schedules table and destroy all generated schedules. "
            "Export/backup schedule data or delete the records manually before proceeding."
        )

    # 2. Safeguard user-based approval records and approval snapshots
    user_appr_count = bind.execute(sa.text(
        "SELECT COUNT(*) FROM roster_approvals "
        "WHERE approver_user_id IS NOT NULL OR approver_snapshot IS NOT NULL;"
    )).scalar()
    if user_appr_count > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0003: Found {user_appr_count} approval records referencing application users "
            "(approver_user_id) or holding user snapshot data (approver_snapshot). "
            "Reverting migration would drop approver_user_id and approver_snapshot, permanently destroying user approval audit history. "
            "Aborting downgrade to prevent data loss."
        )

    # 3. Safeguard unmapped legacy approval records before restoring NOT NULL
    null_emp_count = bind.execute(sa.text("SELECT COUNT(*) FROM roster_approvals WHERE approver_employee_id IS NULL;")).scalar()
    if null_emp_count > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0003: Found {null_emp_count} approval record(s) where "
            "approver_employee_id is NULL. Restoring NOT NULL would fail PostgreSQL constraints. "
            "Map these records to employee accounts or restore from backup before downgrading."
        )

    # 4. Safeguard user-created roster runs and worker execution lease data
    runs_data_count = bind.execute(sa.text(
        "SELECT COUNT(*) FROM roster_runs WHERE "
        "created_by_user_id IS NOT NULL OR "
        "lease_token IS NOT NULL OR "
        "lease_owner_id IS NOT NULL OR "
        "lease_expires_at IS NOT NULL OR "
        "heartbeat_at IS NOT NULL OR "
        "execution_attempt_id IS NOT NULL;"
    )).scalar()
    if runs_data_count > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0003: Found {runs_data_count} roster runs containing user ownership (created_by_user_id) "
            "or active worker execution lease metadata (lease_token, lease_owner_id, lease_expires_at, heartbeat_at, execution_attempt_id). "
            "Reverting migration would drop these columns, destroying audit ownership and active execution state. Aborting downgrade."
        )

    # 5. Safeguard user change logs and changer snapshots
    logs_data_count = bind.execute(sa.text(
        "SELECT COUNT(*) FROM roster_change_logs "
        "WHERE changed_by_user_id IS NOT NULL OR changer_snapshot IS NOT NULL;"
    )).scalar()
    if logs_data_count > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0003: Found {logs_data_count} audit change logs referencing user IDs "
            "or holding changer snapshot metadata. Aborting downgrade to prevent audit data loss."
        )

    # Revert structural changes safely if all tables are verified empty/unreferenced
    op.drop_table('roster_day_schedules')

    op.drop_constraint('fk_roster_logs_changed_user', 'roster_change_logs', type_='foreignkey')
    op.drop_index('ix_roster_change_logs_user_id', table_name='roster_change_logs')
    op.drop_column('roster_change_logs', 'changer_snapshot')
    op.drop_column('roster_change_logs', 'changed_by_user_id')

    op.drop_index('ix_roster_runs_lease_token', table_name='roster_runs')
    op.drop_index('ix_roster_runs_created_user_id', table_name='roster_runs')
    op.drop_constraint('fk_roster_runs_created_user', 'roster_runs', type_='foreignkey')
    op.drop_column('roster_runs', 'execution_attempt_id')
    op.drop_column('roster_runs', 'heartbeat_at')
    op.drop_column('roster_runs', 'lease_expires_at')
    op.drop_column('roster_runs', 'lease_owner_id')
    op.drop_column('roster_runs', 'lease_token')
    op.drop_column('roster_runs', 'created_by_user_id')

    op.drop_constraint('ck_roster_approvals_has_approver', 'roster_approvals', type_='check')
    op.drop_index('uq_roster_approvals_run_user_role', table_name='roster_approvals')
    op.drop_index('uq_roster_approvals_run_emp_role', table_name='roster_approvals')

    op.alter_column('roster_approvals', 'approver_employee_id', existing_type=sa.String(length=20), nullable=False)
    op.create_unique_constraint(
        'roster_approvals_roster_run_id_approver_employee_id_approva_key',
        'roster_approvals',
        ['roster_run_id', 'approver_employee_id', 'approval_role']
    )
    op.drop_index('ix_roster_approvals_user_id', table_name='roster_approvals')
    op.drop_constraint('fk_roster_approvals_user_id', 'roster_approvals', type_='foreignkey')
    op.drop_column('roster_approvals', 'approver_snapshot')
    op.drop_column('roster_approvals', 'approver_user_id')

