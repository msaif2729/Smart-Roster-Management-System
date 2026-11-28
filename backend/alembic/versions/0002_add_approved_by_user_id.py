"""add approved_by_user_id, decided_at, and approver_snapshot to leave_requests and comp_offs

Revision ID: 0002_add_approved_by_user_id
Revises: 0001_create_app_users
Create Date: 2026-11-22

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002_add_approved_by_user_id'
down_revision: Union[str, None] = '0001_create_app_users'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # -------------------------------------------------------------------------
    # 1. LEAVE_REQUESTS: Add approved_by_user_id, decided_at, approver_snapshot
    # -------------------------------------------------------------------------
    op.add_column(
        'leave_requests',
        sa.Column('approved_by_user_id', sa.BigInteger(), nullable=True)
    )
    op.add_column(
        'leave_requests',
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        'leave_requests',
        sa.Column('approver_snapshot', sa.String(length=100), nullable=True)
    )
    # Foreign key with RESTRICT to prevent accidental deletion of approver accounts
    op.create_foreign_key(
        'fk_leave_requests_approved_by_user_id',
        'leave_requests',
        'app_users',
        ['approved_by_user_id'],
        ['user_id'],
        ondelete='RESTRICT'
    )
    op.create_index(
        'ix_leave_requests_approved_by_user_id',
        'leave_requests',
        ['approved_by_user_id']
    )

    # -------------------------------------------------------------------------
    # 2. COMP_OFFS: Add approved_by_user_id, decided_at, approver_snapshot
    # -------------------------------------------------------------------------
    op.add_column(
        'comp_offs',
        sa.Column('approved_by_user_id', sa.BigInteger(), nullable=True)
    )
    op.add_column(
        'comp_offs',
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        'comp_offs',
        sa.Column('approver_snapshot', sa.String(length=100), nullable=True)
    )
    # Foreign key with RESTRICT to prevent accidental deletion of approver accounts
    op.create_foreign_key(
        'fk_comp_offs_approved_by_user_id',
        'comp_offs',
        'app_users',
        ['approved_by_user_id'],
        ['user_id'],
        ondelete='RESTRICT'
    )
    op.create_index(
        'ix_comp_offs_approved_by_user_id',
        'comp_offs',
        ['approved_by_user_id']
    )


def downgrade() -> None:
    # 1. Revert comp_offs
    op.drop_constraint('fk_comp_offs_approved_by_user_id', 'comp_offs', type_='foreignkey')
    op.drop_index('ix_comp_offs_approved_by_user_id', table_name='comp_offs')
    op.drop_column('comp_offs', 'approver_snapshot')
    op.drop_column('comp_offs', 'decided_at')
    op.drop_column('comp_offs', 'approved_by_user_id')

    # 2. Revert leave_requests
    op.drop_constraint('fk_leave_requests_approved_by_user_id', 'leave_requests', type_='foreignkey')
    op.drop_index('ix_leave_requests_approved_by_user_id', table_name='leave_requests')
    op.drop_column('leave_requests', 'approver_snapshot')
    op.drop_column('leave_requests', 'decided_at')
    op.drop_column('leave_requests', 'approved_by_user_id')

