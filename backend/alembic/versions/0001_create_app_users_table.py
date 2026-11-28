"""create app_users table for authentication

Revision ID: 0001_create_app_users
Revises: 
Create Date: 2026-11-22

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0001_create_app_users'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Safely create app_users table without touching any existing 22 tables
    op.create_table(
        'app_users',
        sa.Column('user_id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('username', sa.String(length=50), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('hashed_password', sa.String(length=255), nullable=False),
        sa.Column('role', sa.String(length=30), server_default='OPERATIONS_MANAGER', nullable=False),
        sa.Column('employee_id', sa.String(length=20), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("role IN ('ADMIN', 'OPERATIONS_MANAGER', 'POD_LEAD')", name='chk_app_users_role'),
        sa.ForeignKeyConstraint(['employee_id'], ['employees.employee_id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('user_id'),
        sa.UniqueConstraint('employee_id', name='uq_app_users_employee_id')
    )

    # 2. Case-insensitive unique indexes on username and email
    op.execute("CREATE UNIQUE INDEX ix_app_users_username_lower ON app_users (LOWER(username));")
    op.execute("CREATE UNIQUE INDEX ix_app_users_email_lower ON app_users (LOWER(email));")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_app_users_email_lower;")
    op.execute("DROP INDEX IF EXISTS ix_app_users_username_lower;")
    op.drop_table('app_users')
