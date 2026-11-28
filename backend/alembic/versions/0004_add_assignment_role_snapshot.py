"""add assignment_role snapshot column to roster_assignments

Revision ID: 0004_add_assignment_role_snapshot
Revises: 0003_add_roster_approval_lease
Create Date: 2026-11-26

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0004_add_assignment_role'
down_revision: Union[str, None] = '0003_add_roster_approval_lease'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable assignment_role snapshot column without fabricating roles for legacy rows."""
    op.add_column(
        'roster_assignments',
        sa.Column('assignment_role', sa.String(length=20), nullable=True),
    )
    op.create_check_constraint(
        'ck_roster_assignments_assignment_role',
        'roster_assignments',
        "assignment_role IS NULL OR assignment_role IN ('PRIMARY', 'BACKUP')",
    )


def downgrade() -> None:
    """Safely revert assignment_role snapshot column only if no snapshotted roles would be lost."""
    bind = op.get_bind()
    role_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM roster_assignments WHERE assignment_role IS NOT NULL;")
    ).scalar()
    if role_count > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0004: Found {role_count} roster_assignments row(s) with "
            "persisted assignment_role snapshots. Reverting migration would destroy historical role audit data."
        )
    op.drop_constraint('ck_roster_assignments_assignment_role', 'roster_assignments', type_='check')
    op.drop_column('roster_assignments', 'assignment_role')
