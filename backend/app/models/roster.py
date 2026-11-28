from sqlalchemy import Column, String, Boolean, Numeric, Date, DateTime, Text, BigInteger, Integer, ForeignKey, CheckConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from app.db.base import Base


class RosterRun(Base):
    __tablename__ = "roster_runs"

    roster_run_id = Column(BigInteger, primary_key=True, autoincrement=True)
    roster_name = Column(String(150), nullable=False)
    roster_month = Column(Date, nullable=False)
    mode = Column(String(20), nullable=False)  # 'STRICT', 'DIAGNOSTIC'
    status = Column(String(30), nullable=False, default="DRAFT")
    solver_status = Column(String(30), nullable=True)
    objective_value = Column(Numeric(18, 4), nullable=True)
    solver_time_seconds = Column(Numeric(10, 3), nullable=True)
    created_by = Column(String(20), ForeignKey("employees.employee_id", ondelete="SET NULL"), nullable=True)
    created_by_user_id = Column(BigInteger, ForeignKey("app_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    published_at = Column(DateTime(timezone=True), nullable=True)
    notes = Column(Text, nullable=True)
    lease_token = Column(String(64), nullable=True)
    lease_owner_id = Column(String(64), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    execution_attempt_id = Column(Integer, nullable=True, default=0)

    # Relationships
    creator = relationship("Employee", foreign_keys=[created_by])
    creator_user = relationship("AppUser", foreign_keys=[created_by_user_id])
    day_schedules = relationship("RosterDaySchedule", back_populates="roster_run", cascade="all, delete-orphan")
    assignments = relationship("RosterAssignment", back_populates="roster_run", cascade="all, delete-orphan")
    conflicts = relationship("RosterConflict", back_populates="roster_run", cascade="all, delete-orphan")
    approvals = relationship("RosterApproval", back_populates="roster_run", cascade="all, delete-orphan")
    change_logs = relationship("RosterChangeLog", back_populates="roster_run", cascade="all, delete-orphan")
    replacement_off_obligations = relationship(
        "RosterReplacementOffObligation",
        foreign_keys="RosterReplacementOffObligation.roster_run_id",
        back_populates="roster_run",
        passive_deletes=True,
    )
    origin_replacement_off_obligations = relationship(
        "RosterReplacementOffObligation",
        foreign_keys="RosterReplacementOffObligation.origin_roster_run_id",
        back_populates="origin_roster_run",
        passive_deletes=True,
    )


class RosterDaySchedule(Base):
    __tablename__ = "roster_day_schedules"

    day_schedule_id = Column(BigInteger, primary_key=True, autoincrement=True)
    roster_run_id = Column(BigInteger, ForeignKey("roster_runs.roster_run_id", ondelete="CASCADE"), nullable=False)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    work_date = Column(Date, nullable=False)
    status = Column(String(20), nullable=False)
    shift_id = Column(String(20), ForeignKey("shifts.shift_id", ondelete="SET NULL"), nullable=True)
    assigned_hours = Column(Numeric(5, 2), nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    roster_run = relationship("RosterRun", back_populates="day_schedules")
    employee = relationship("Employee")
    shift = relationship("Shift")


class RosterAssignment(Base):
    __tablename__ = "roster_assignments"
    __table_args__ = (
        CheckConstraint(
            "assignment_role IS NULL OR assignment_role IN ('PRIMARY', 'BACKUP', 'TEMPORARY')",
            name="ck_roster_assignments_assignment_role",
        ),
    )

    roster_assignment_id = Column(BigInteger, primary_key=True, autoincrement=True)
    roster_run_id = Column(BigInteger, ForeignKey("roster_runs.roster_run_id", ondelete="CASCADE"), nullable=False)
    employee_id = Column(String(20), ForeignKey("employees.employee_id"), nullable=False)
    brand_id = Column(String(20), ForeignKey("brands.brand_id"), nullable=False)
    process_id = Column(String(20), ForeignKey("processes.process_id"), nullable=False)
    work_date = Column(Date, nullable=False)
    shift_id = Column(String(20), ForeignKey("shifts.shift_id", ondelete="SET NULL"), nullable=True)
    assignment_status = Column(String(20), nullable=False, default="WORK")
    assignment_role = Column(String(20), nullable=True)
    assigned_hours = Column(Numeric(5, 2), nullable=False, default=0)
    is_manual_override = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    roster_run = relationship("RosterRun", back_populates="assignments")
    employee = relationship("Employee")
    brand = relationship("Brand")
    process = relationship("Process")
    shift = relationship("Shift")


class RosterConflict(Base):
    __tablename__ = "roster_conflicts"

    conflict_id = Column(BigInteger, primary_key=True, autoincrement=True)
    roster_run_id = Column(BigInteger, ForeignKey("roster_runs.roster_run_id", ondelete="CASCADE"), nullable=False)
    conflict_code = Column(String(50), nullable=False)
    severity = Column(String(20), nullable=False)  # 'INFO', 'WARNING', 'ERROR', 'CRITICAL'
    brand_id = Column(String(20), ForeignKey("brands.brand_id", ondelete="SET NULL"), nullable=True)
    process_id = Column(String(20), ForeignKey("processes.process_id", ondelete="SET NULL"), nullable=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="SET NULL"), nullable=True)
    conflict_date = Column(Date, nullable=True)
    required_value = Column(Numeric(10, 2), nullable=True)
    actual_value = Column(Numeric(10, 2), nullable=True)
    message = Column(Text, nullable=False)
    resolution_status = Column(String(20), nullable=False, default="OPEN")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    roster_run = relationship("RosterRun", back_populates="conflicts")
    brand = relationship("Brand")
    process = relationship("Process")
    employee = relationship("Employee")


class RosterApproval(Base):
    __tablename__ = "roster_approvals"

    approval_id = Column(BigInteger, primary_key=True, autoincrement=True)
    roster_run_id = Column(BigInteger, ForeignKey("roster_runs.roster_run_id", ondelete="CASCADE"), nullable=False)
    pod_id = Column(String(20), ForeignKey("pods.pod_id", ondelete="RESTRICT"), nullable=True)
    submission_round = Column(Integer, nullable=False, default=1)
    approver_employee_id = Column(String(20), ForeignKey("employees.employee_id"), nullable=True)
    approver_user_id = Column(BigInteger, ForeignKey("app_users.user_id", ondelete="RESTRICT"), nullable=True)
    approver_snapshot = Column(String(100), nullable=True)
    submitted_by_user_id = Column(BigInteger, ForeignKey("app_users.user_id", ondelete="RESTRICT"), nullable=True)
    submitted_by_snapshot = Column(String(100), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    approval_role = Column(String(30), nullable=False)  # 'POD_LEAD', 'OPERATIONS_MANAGER', 'ADMIN'
    decision = Column(String(20), nullable=False)  # 'PENDING', 'APPROVED', 'REJECTED'
    comments = Column(Text, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    roster_run = relationship("RosterRun", back_populates="approvals")
    pod = relationship("Pod")
    approver = relationship("Employee", foreign_keys=[approver_employee_id])
    approver_user = relationship("AppUser", foreign_keys=[approver_user_id])
    submitter_user = relationship("AppUser", foreign_keys=[submitted_by_user_id])


class RosterChangeLog(Base):
    __tablename__ = "roster_change_logs"

    change_log_id = Column(BigInteger, primary_key=True, autoincrement=True)
    roster_run_id = Column(BigInteger, ForeignKey("roster_runs.roster_run_id", ondelete="CASCADE"), nullable=False)
    changed_by = Column(String(20), ForeignKey("employees.employee_id", ondelete="SET NULL"), nullable=True)
    changed_by_user_id = Column(BigInteger, ForeignKey("app_users.user_id", ondelete="SET NULL"), nullable=True)
    changer_snapshot = Column(String(100), nullable=True)
    change_type = Column(String(30), nullable=False)  # 'MANUAL_EDIT', 'LEAVE_CHANGE', 'REGENERATION', 'APPROVAL', 'PUBLISH', 'OTHER'
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(String(50), nullable=True)
    before_data = Column(JSONB, nullable=True)
    after_data = Column(JSONB, nullable=True)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    roster_run = relationship("RosterRun", back_populates="change_logs")
    changer = relationship("Employee")
    changer_user = relationship("AppUser", foreign_keys=[changed_by_user_id])


class RosterReplacementOffObligation(Base):
    __tablename__ = "roster_replacement_off_obligations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING_MANAGER_SELECTION', 'RESOLVED')",
            name="ck_rep_off_status",
        ),
        CheckConstraint(
            "(status = 'PENDING_MANAGER_SELECTION' AND selected_replacement_date IS NULL) "
            "OR (status = 'RESOLVED' AND selected_replacement_date IS NOT NULL)",
            name="ck_rep_off_resolution_pair",
        ),
    )

    obligation_id = Column(BigInteger, primary_key=True, autoincrement=True)
    origin_roster_run_id = Column(
        BigInteger, ForeignKey("roster_runs.roster_run_id", ondelete="RESTRICT"), nullable=False
    )
    roster_run_id = Column(
        BigInteger, ForeignKey("roster_runs.roster_run_id", ondelete="RESTRICT"), nullable=False
    )
    employee_id = Column(
        String(20), ForeignKey("employees.employee_id", ondelete="RESTRICT"), nullable=False
    )
    holiday_date = Column(Date, nullable=False)
    holiday_id = Column(
        String(20), ForeignKey("public_holidays.holiday_id", ondelete="SET NULL"), nullable=True
    )
    holiday_name = Column(String(120), nullable=True)
    source_reason = Column(String(60), nullable=False, default="PUBLIC_HOLIDAY_ON_FIXED_WEEKLY_OFF")
    status = Column(String(30), nullable=False, default="PENDING_MANAGER_SELECTION")
    is_carried_over = Column(Boolean, nullable=False, default=False)
    requires_carry_forward_review = Column(Boolean, nullable=False, default=False)
    selected_replacement_date = Column(Date, nullable=True)
    resolved_by_user_id = Column(
        BigInteger, ForeignKey("app_users.user_id", ondelete="RESTRICT"), nullable=True
    )
    resolved_by_employee_id = Column(
        String(20), ForeignKey("employees.employee_id", ondelete="SET NULL"), nullable=True
    )
    resolver_snapshot = Column(String(100), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolution_notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    origin_roster_run = relationship(
        "RosterRun",
        foreign_keys=[origin_roster_run_id],
        back_populates="origin_replacement_off_obligations",
    )
    roster_run = relationship(
        "RosterRun",
        foreign_keys=[roster_run_id],
        back_populates="replacement_off_obligations",
    )
    employee = relationship("Employee", foreign_keys=[employee_id])
    resolver_user = relationship("AppUser", foreign_keys=[resolved_by_user_id])
    resolver_employee = relationship("Employee", foreign_keys=[resolved_by_employee_id])

