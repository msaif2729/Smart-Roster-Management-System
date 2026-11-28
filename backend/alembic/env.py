import os
import sys
from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context

# Add backend directory to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set database URL dynamically from app settings
config.set_main_option("sqlalchemy.url", settings.get_database_url())

target_metadata = Base.metadata

EXISTING_TABLES = {
    "brands", "comp_offs", "coverage_requirements", "employee_assignments",
    "employee_availability", "employee_capacity", "employee_preferences",
    "employee_qualifications", "employees", "leave_requests", "pods",
    "process_working_rules", "processes", "public_holidays", "roster_approvals",
    "roster_assignments", "roster_change_logs", "roster_conflicts", "roster_runs",
    "shifts", "weekly_off_policies", "weekly_off_policy_days"
}


def include_object(object, name, type_, reflected, compare_to):
    """
    Safeguard: Never alter or drop the existing 22 database tables.
    """
    if type_ == "table" and name in EXISTING_TABLES and reflected:
        return False
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
