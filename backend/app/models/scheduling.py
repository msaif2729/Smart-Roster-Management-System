from sqlalchemy import Column, String, Boolean, Numeric, Date, DateTime, Time, Text, SmallInteger, Integer, BigInteger, ForeignKey, func
from sqlalchemy.orm import relationship
from app.db.base import Base


class ProcessWorkingRule(Base):
    __tablename__ = "process_working_rules"

    working_rule_id = Column(String(20), primary_key=True)
    brand_id = Column(String(20), ForeignKey("brands.brand_id", ondelete="CASCADE"), nullable=False)
    process_id = Column(String(20), ForeignKey("processes.process_id", ondelete="CASCADE"), nullable=False)
    monday = Column(Boolean, nullable=False, default=True)
    tuesday = Column(Boolean, nullable=False, default=True)
    wednesday = Column(Boolean, nullable=False, default=True)
    thursday = Column(Boolean, nullable=False, default=True)
    friday = Column(Boolean, nullable=False, default=True)
    saturday = Column(Boolean, nullable=False, default=False)
    sunday = Column(Boolean, nullable=False, default=False)
    public_holiday_policy = Column(String(20), nullable=False, default="CLOSED")
    effective_from = Column(Date, nullable=False)
    effective_to = Column(Date, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    # Relationships
    brand = relationship("Brand", back_populates="working_rules")
    process = relationship("Process", back_populates="working_rules")


class CoverageRequirement(Base):
    __tablename__ = "coverage_requirements"

    coverage_requirement_id = Column(String(20), primary_key=True)
    brand_id = Column(String(20), ForeignKey("brands.brand_id", ondelete="CASCADE"), nullable=False)
    process_id = Column(String(20), ForeignKey("processes.process_id", ondelete="CASCADE"), nullable=False)
    minimum_staff = Column(Integer, nullable=False, default=1)
    maximum_staff = Column(Integer, nullable=True)
    required_hours_per_employee = Column(Numeric(5, 2), nullable=False, default=1.0)
    effective_from = Column(Date, nullable=False)
    effective_to = Column(Date, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    # Relationships
    brand = relationship("Brand", back_populates="coverage_requirements")
    process = relationship("Process", back_populates="coverage_requirements")


class SchedulingDefault(Base):
    __tablename__ = "scheduling_defaults"

    default_id = Column(SmallInteger, primary_key=True, default=1)
    default_min_offs_per_week = Column(SmallInteger, nullable=False, default=1)
    default_max_offs_per_week = Column(SmallInteger, nullable=False, default=2)
    default_weekly_off_policy_type = Column(String(20), nullable=False, default="FLEXIBLE")
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class WeeklyOffPolicy(Base):
    __tablename__ = "weekly_off_policies"

    weekly_off_policy_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    offs_per_week = Column(SmallInteger, nullable=False, default=1)
    max_offs_per_week = Column(SmallInteger, nullable=True)
    policy_type = Column(String(20), nullable=False, default="FLEXIBLE")
    effective_from = Column(Date, nullable=False)
    effective_to = Column(Date, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    # Relationships
    employee = relationship("Employee", back_populates="weekly_off_policies")
    days = relationship("WeeklyOffPolicyDay", back_populates="policy", cascade="all, delete-orphan")


class WeeklyOffPolicyDay(Base):
    __tablename__ = "weekly_off_policy_days"

    weekly_off_policy_day_id = Column(BigInteger, primary_key=True, autoincrement=True)
    weekly_off_policy_id = Column(String(20), ForeignKey("weekly_off_policies.weekly_off_policy_id", ondelete="CASCADE"), nullable=False)
    weekday = Column(SmallInteger, nullable=False)  # 0=Monday, ..., 6=Sunday

    # Relationships
    policy = relationship("WeeklyOffPolicy", back_populates="days")


class Shift(Base):
    __tablename__ = "shifts"

    shift_id = Column(String(20), primary_key=True)
    shift_code = Column(String(30), unique=True, nullable=False)
    shift_name = Column(String(100), nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    break_minutes = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)


class EmployeePreference(Base):
    __tablename__ = "employee_preferences"

    preference_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    preference_type = Column(String(30), nullable=False)
    weekday = Column(SmallInteger, nullable=True)  # 0=Monday, ..., 6=Sunday
    specific_date = Column(Date, nullable=True)
    preferred_shift_id = Column(String(20), ForeignKey("shifts.shift_id", ondelete="SET NULL"), nullable=True)
    preference_group_id = Column(String(30), nullable=True)
    preference_rank = Column(SmallInteger, nullable=False, default=1)
    weight = Column(SmallInteger, nullable=False, default=5)
    is_active = Column(Boolean, nullable=False, default=True)

    # Relationships
    employee = relationship("Employee", back_populates="preferences")
    shift = relationship("Shift")


class PublicHoliday(Base):
    __tablename__ = "public_holidays"

    holiday_id = Column(String(20), primary_key=True)
    holiday_name = Column(String(120), nullable=False)
    holiday_date = Column(Date, nullable=False)
    region_code = Column(String(20), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)


class EmployeeAvailability(Base):
    __tablename__ = "employee_availability"

    availability_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    availability_date = Column(Date, nullable=False)
    availability_status = Column(String(20), nullable=False)
    reason = Column(Text, nullable=True)
    source = Column(String(20), nullable=False, default="MANAGER")

    # Relationships
    employee = relationship("Employee", back_populates="availabilities")


class LeaveRequest(Base):
    __tablename__ = "leave_requests"

    leave_request_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    leave_type = Column(String(20), nullable=False)
    status = Column(String(20), nullable=False, default="PENDING")
    reason = Column(Text, nullable=True)
    requested_at = Column(Date, nullable=False, default=func.current_date())
    approved_by = Column(String(20), ForeignKey("employees.employee_id", ondelete="SET NULL"), nullable=True)
    approved_by_user_id = Column(BigInteger, ForeignKey("app_users.user_id", ondelete="RESTRICT"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    approver_snapshot = Column(String(100), nullable=True)

    # Relationships
    employee = relationship("Employee", foreign_keys=[employee_id], back_populates="leave_requests")
    approver = relationship("Employee", foreign_keys=[approved_by])
    approver_user = relationship("AppUser", foreign_keys=[approved_by_user_id])


class CompOff(Base):
    __tablename__ = "comp_offs"

    comp_off_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    comp_off_date = Column(Date, nullable=False)
    earned_date = Column(Date, nullable=True)
    status = Column(String(20), nullable=False, default="PENDING")
    approved_by = Column(String(20), ForeignKey("employees.employee_id", ondelete="SET NULL"), nullable=True)
    reason = Column(Text, nullable=True)
    approved_by_user_id = Column(BigInteger, ForeignKey("app_users.user_id", ondelete="RESTRICT"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    approver_snapshot = Column(String(100), nullable=True)

    # Relationships
    employee = relationship("Employee", foreign_keys=[employee_id], back_populates="comp_offs")
    approver = relationship("Employee", foreign_keys=[approved_by])
    approver_user = relationship("AppUser", foreign_keys=[approved_by_user_id])


class EmployeeCapacity(Base):
    __tablename__ = "employee_capacity"

    capacity_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    max_hours_per_day = Column(Numeric(5, 2), nullable=False)
    max_hours_per_week = Column(Numeric(5, 2), nullable=False)
    min_rest_hours_between_shifts = Column(Numeric(5, 2), nullable=False, default=11.0)
    effective_from = Column(Date, nullable=False)
    effective_to = Column(Date, nullable=True)

    # Relationships
    employee = relationship("Employee", back_populates="capacities")
