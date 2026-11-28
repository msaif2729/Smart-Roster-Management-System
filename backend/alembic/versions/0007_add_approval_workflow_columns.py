"""add pod scoping, submission tracking, and round uniqueness to roster_approvals for Step 10D

Revision ID: 0007_add_approval_pod_round
Revises: 0006_add_replacement_offs
Create Date: 2026-11-26

Why this migration is required:
- `roster_approvals` previously lacked `pod_id` (`pods` FK) needed to isolate POD_LEAD
  reviews per pod and block cross-pod approvals at both API and DB levels.
- Supporting multi-round submission after rejection while preserving historical rows requires
  `submission_round` and submission metadata (`submitted_by_user_id`, `submitted_by_snapshot`,
  `submitted_at`, `created_at`).
- Queueing pending workflow slots (`OPERATIONS_MANAGER` / pod slots before claim) and ADMIN
  oversight requires allowing `PENDING` slots with nullable approver until decided and allowing
  `'ADMIN'` in `roster_approvals_approval_role_check`, while preventing duplicate slots per
  `(roster_run_id, submission_round, approval_role, COALESCE(pod_id, ''))`.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = '0007_add_approval_pod_round'
down_revision: Union[str, None] = '0006_add_replacement_offs'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('roster_approvals', sa.Column('pod_id', sa.String(length=20), nullable=True))
    op.add_column(
        'roster_approvals',
        sa.Column('submission_round', sa.Integer(), server_default='1', nullable=False),
    )
    op.add_column('roster_approvals', sa.Column('submitted_by_user_id', sa.BigInteger(), nullable=True))
    op.add_column('roster_approvals', sa.Column('submitted_by_snapshot', sa.String(length=100), nullable=True))
    op.add_column('roster_approvals', sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        'roster_approvals',
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )

    op.create_foreign_key(
        'fk_roster_approvals_pod_id',
        'roster_approvals',
        'pods',
        ['pod_id'],
        ['pod_id'],
        ondelete='RESTRICT',
    )
    op.create_foreign_key(
        'fk_roster_approvals_submitted_by_user_id',
        'roster_approvals',
        'app_users',
        ['submitted_by_user_id'],
        ['user_id'],
        ondelete='RESTRICT',
    )

    op.drop_constraint('roster_approvals_approval_role_check', 'roster_approvals', type_='check')
    op.create_check_constraint(
        'roster_approvals_approval_role_check',
        'roster_approvals',
        "approval_role IN ('POD_LEAD', 'OPERATIONS_MANAGER', 'ADMIN')",
    )

    op.drop_constraint('ck_roster_approvals_has_approver', 'roster_approvals', type_='check')
    op.create_check_constraint(
        'ck_roster_approvals_has_approver',
        'roster_approvals',
        "(decision = 'PENDING') OR (approver_user_id IS NOT NULL) OR (approver_employee_id IS NOT NULL)",
    )

    op.drop_index('uq_roster_approvals_run_emp_role', table_name='roster_approvals')
    op.drop_index('uq_roster_approvals_run_user_role', table_name='roster_approvals')

    op.execute("""
        CREATE UNIQUE INDEX uq_roster_approvals_round_role_pod
        ON roster_approvals (roster_run_id, submission_round, approval_role, COALESCE(pod_id, ''))
    """)
    op.create_index('ix_roster_approvals_pod_id', 'roster_approvals', ['pod_id'])
    op.create_index(
        'ix_roster_approvals_run_decision',
        'roster_approvals',
        ['roster_run_id', 'decision', 'submission_round'],
    )


def downgrade() -> None:
    bind = op.get_bind()
    blocking_cnt = bind.execute(
        sa.text("""
            SELECT COUNT(*) FROM roster_approvals
            WHERE pod_id IS NOT NULL
               OR submission_round > 1
               OR approval_role = 'ADMIN'
               OR (decision = 'PENDING' AND approver_user_id IS NULL AND approver_employee_id IS NULL)
        """)
    ).scalar()
    if blocking_cnt and blocking_cnt > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0007: Found {blocking_cnt} approval row(s) relying on pod_id, "
            "submission_round, ADMIN role, or unassigned PENDING slots."
        )

    dup_user_cnt = bind.execute(
        sa.text("""
            SELECT COUNT(*) FROM (
                SELECT roster_run_id, approver_user_id, approval_role
                FROM roster_approvals
                WHERE approver_user_id IS NOT NULL
                GROUP BY 1, 2, 3 HAVING COUNT(*) > 1
            ) t
        """)
    ).scalar()
    if dup_user_cnt and dup_user_cnt > 0:
        raise RuntimeError("CANNOT DOWNGRADE MIGRATION 0007: Duplicate user/role approval rows exist.")

    op.drop_index('ix_roster_approvals_run_decision', table_name='roster_approvals')
    op.drop_index('ix_roster_approvals_pod_id', table_name='roster_approvals')
    op.execute("DROP INDEX IF EXISTS uq_roster_approvals_round_role_pod")

    op.execute("""
        CREATE UNIQUE INDEX uq_roster_approvals_run_emp_role
        ON roster_approvals (roster_run_id, approver_employee_id, approval_role)
        WHERE approver_employee_id IS NOT NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_roster_approvals_run_user_role
        ON roster_approvals (roster_run_id, approver_user_id, approval_role)
        WHERE approver_user_id IS NOT NULL
    """)

    op.drop_constraint('ck_roster_approvals_has_approver', 'roster_approvals', type_='check')
    op.create_check_constraint(
        'ck_roster_approvals_has_approver',
        'roster_approvals',
        "(approver_user_id IS NOT NULL) OR (approver_employee_id IS NOT NULL)",
    )

    op.drop_constraint('roster_approvals_approval_role_check', 'roster_approvals', type_='check')
    op.create_check_constraint(
        'roster_approvals_approval_role_check',
        'roster_approvals',
        "approval_role IN ('POD_LEAD', 'OPERATIONS_MANAGER')",
    )

    op.drop_constraint('fk_roster_approvals_submitted_by_user_id', 'roster_approvals', type_='foreignkey')
    op.drop_constraint('fk_roster_approvals_pod_id', 'roster_approvals', type_='foreignkey')
    op.drop_column('roster_approvals', 'created_at')
    op.drop_column('roster_approvals', 'submitted_at')
    op.drop_column('roster_approvals', 'submitted_by_snapshot')
    op.drop_column('roster_approvals', 'submitted_by_user_id')
    op.drop_column('roster_approvals', 'submission_round')
    op.drop_column('roster_approvals', 'pod_id')
