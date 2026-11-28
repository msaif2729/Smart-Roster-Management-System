"""allow TEMPORARY in roster_assignments.assignment_role check constraint

Revision ID: 0005_allow_temporary_role
Revises: 0004_add_assignment_role
Create Date: 2026-11-26

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0005_allow_temporary_role'
down_revision: Union[str, None] = '0004_add_assignment_role'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Expand ck_roster_assignments_assignment_role to preserve PRIMARY, BACKUP, and TEMPORARY."""
    op.drop_constraint('ck_roster_assignments_assignment_role', 'roster_assignments', type_='check')
    op.create_check_constraint(
        'ck_roster_assignments_assignment_role',
        'roster_assignments',
        "assignment_role IS NULL OR assignment_role IN ('PRIMARY', 'BACKUP', 'TEMPORARY')",
    )


def downgrade() -> None:
    """Restore original PRIMARY/BACKUP constraint only if no TEMPORARY snapshots would break."""
    bind = op.get_bind()
    temp_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM roster_assignments WHERE assignment_role = 'TEMPORARY';")
    ).scalar()
    if temp_count > 0:
        raise RuntimeError(
            f"CANNOT DOWNGRADE MIGRATION 0005: Found {temp_count} roster_assignments row(s) with "
            "assignment_role='TEMPORARY'. Restoring PRIMARY/BACKUP-only constraint would violate data integrity."
        )
    op.drop_constraint('ck_roster_assignments_assignment_role', 'roster_assignments', type_='check')
    op.create_check_constraint(
        'ck_roster_assignments_assignment_role',
        'roster_assignments',
        "assignment_role IS NULL OR assignment_role IN ('PRIMARY', 'BACKUP')",
    )
