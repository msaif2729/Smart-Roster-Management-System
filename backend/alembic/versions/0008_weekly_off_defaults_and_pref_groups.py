"""Add weekly-off min/max bounds, global scheduling defaults, and preference grouping/ranking

Revision ID: 0008_weekly_off_and_pref_groups
Revises: 0007_add_approval_pod_round
Create Date: 2026-12-01

Phase 1 additive schema enhancement:
1. weekly_off_policies: add nullable `max_offs_per_week` SMALLINT with CHECK
   constraints (0..7 and >= offs_per_week). Preserves all existing rows (NULL).
2. scheduling_defaults: introduce singleton global defaults row (default_id = 1)
   with default_min_offs_per_week = 1, default_max_offs_per_week = 2,
   default_weekly_off_policy_type = 'FLEXIBLE'.
3. employee_preferences: add nullable `preference_group_id` and `preference_rank`
   (DEFAULT 1, CHECK >= 1) + supporting index, preserving all existing rows.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0008_weekly_off_and_pref_groups"
down_revision: Union[str, None] = "0007_add_approval_pod_round"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A. weekly_off_policies: nullable max_offs_per_week with 0..7 and >= offs_per_week checks
    op.add_column(
        "weekly_off_policies",
        sa.Column("max_offs_per_week", sa.SmallInteger(), nullable=True),
    )
    op.create_check_constraint(
        "ck_weekly_off_policies_max_offs_range",
        "weekly_off_policies",
        "max_offs_per_week IS NULL OR (max_offs_per_week >= 0 AND max_offs_per_week <= 7)",
    )
    op.create_check_constraint(
        "ck_weekly_off_policies_max_ge_min",
        "weekly_off_policies",
        "max_offs_per_week IS NULL OR max_offs_per_week >= offs_per_week",
    )

    # B. scheduling_defaults: singleton global defaults configuration
    op.create_table(
        "scheduling_defaults",
        sa.Column("default_id", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("default_min_offs_per_week", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("default_max_offs_per_week", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column(
            "default_weekly_off_policy_type",
            sa.String(length=20),
            nullable=False,
            server_default="FLEXIBLE",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("default_id"),
        sa.CheckConstraint("default_id = 1", name="ck_scheduling_defaults_singleton"),
        sa.CheckConstraint(
            "default_min_offs_per_week >= 0 AND default_min_offs_per_week <= 7",
            name="ck_scheduling_defaults_min_range",
        ),
        sa.CheckConstraint(
            "default_max_offs_per_week >= 0 AND default_max_offs_per_week <= 7",
            name="ck_scheduling_defaults_max_range",
        ),
        sa.CheckConstraint(
            "default_max_offs_per_week >= default_min_offs_per_week",
            name="ck_scheduling_defaults_max_ge_min",
        ),
        sa.CheckConstraint(
            "default_weekly_off_policy_type IN ('FIXED', 'FLEXIBLE')",
            name="ck_scheduling_defaults_policy_type",
        ),
    )
    op.execute(
        """
        INSERT INTO scheduling_defaults (
            default_id,
            default_min_offs_per_week,
            default_max_offs_per_week,
            default_weekly_off_policy_type
        )
        VALUES (1, 1, 2, 'FLEXIBLE')
        ON CONFLICT (default_id) DO NOTHING
        """
    )

    # C. employee_preferences: preference grouping and ranking
    op.add_column(
        "employee_preferences",
        sa.Column("preference_group_id", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "employee_preferences",
        sa.Column("preference_rank", sa.SmallInteger(), nullable=False, server_default="1"),
    )
    op.create_check_constraint(
        "ck_employee_preferences_rank_positive",
        "employee_preferences",
        "preference_rank >= 1",
    )
    op.create_index(
        "ix_employee_preferences_group_rank",
        "employee_preferences",
        ["employee_id", "preference_group_id", "preference_rank"],
    )


def downgrade() -> None:
    op.drop_index("ix_employee_preferences_group_rank", table_name="employee_preferences")
    op.drop_constraint("ck_employee_preferences_rank_positive", "employee_preferences", type_="check")
    op.drop_column("employee_preferences", "preference_rank")
    op.drop_column("employee_preferences", "preference_group_id")

    op.drop_table("scheduling_defaults")

    op.drop_constraint("ck_weekly_off_policies_max_ge_min", "weekly_off_policies", type_="check")
    op.drop_constraint("ck_weekly_off_policies_max_offs_range", "weekly_off_policies", type_="check")
    op.drop_column("weekly_off_policies", "max_offs_per_week")
