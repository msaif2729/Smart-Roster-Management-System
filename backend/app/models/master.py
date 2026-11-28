from sqlalchemy import Column, String, Boolean, Numeric, Date, DateTime, Text, SmallInteger, ForeignKey, func
from sqlalchemy.orm import relationship
from sqlalchemy.ext.hybrid import hybrid_property
from app.db.base import Base


class Pod(Base):
    __tablename__ = "pods"

    pod_id = Column(String(20), primary_key=True)
    pod_code = Column(String(30), unique=True, nullable=False)
    pod_name = Column(String(100), unique=True, nullable=False)
    lead_employee_id = Column(String(20), ForeignKey("employees.employee_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    lead = relationship("Employee", foreign_keys=[lead_employee_id], post_update=True)
    members = relationship("Employee", foreign_keys="Employee.pod_id", back_populates="pod")


class Employee(Base):
    __tablename__ = "employees"

    employee_id = Column(String(20), primary_key=True)
    employee_code = Column(String(30), unique=True, nullable=False)
    first_name = Column(String(80), nullable=False)
    last_name = Column(String(80), nullable=True)
    email = Column(String(255), unique=True, nullable=False)
    pod_id = Column(String(20), ForeignKey("pods.pod_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    employment_status = Column(String(20), nullable=False, default="ACTIVE")
    employment_type = Column(String(20), nullable=False, default="FULL_TIME")
    daily_capacity_hours = Column(Numeric(5, 2), nullable=False, default=8.0)
    weekly_capacity_hours = Column(Numeric(5, 2), nullable=False, default=48.0)
    hire_date = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    pod = relationship("Pod", foreign_keys=[pod_id], back_populates="members")
    qualifications = relationship("EmployeeQualification", back_populates="employee", cascade="all, delete-orphan")
    assignments = relationship("EmployeeAssignment", back_populates="employee", cascade="all, delete-orphan")
    weekly_off_policies = relationship("WeeklyOffPolicy", back_populates="employee", cascade="all, delete-orphan")
    preferences = relationship("EmployeePreference", back_populates="employee", cascade="all, delete-orphan")
    availabilities = relationship("EmployeeAvailability", back_populates="employee", cascade="all, delete-orphan")
    leave_requests = relationship("LeaveRequest", foreign_keys="LeaveRequest.employee_id", back_populates="employee", cascade="all, delete-orphan")
    comp_offs = relationship("CompOff", foreign_keys="CompOff.employee_id", back_populates="employee", cascade="all, delete-orphan")
    capacities = relationship("EmployeeCapacity", back_populates="employee", cascade="all, delete-orphan")

    @hybrid_property
    def full_name(self):
        if self.last_name:
            return f"{self.first_name} {self.last_name}"
        return self.first_name

    @full_name.expression
    def full_name(cls):
        return func.concat(cls.first_name, " ", func.coalesce(cls.last_name, ""))


class Brand(Base):
    __tablename__ = "brands"

    brand_id = Column(String(20), primary_key=True)
    brand_code = Column(String(30), unique=True, nullable=False)
    brand_name = Column(String(120), unique=True, nullable=False)
    staffing_type = Column(String(30), nullable=False)
    region_code = Column(String(20), nullable=False, default="IN-MH")
    timezone = Column(String(60), nullable=False, default="Asia/Kolkata")
    active = Column(Boolean, nullable=False, default=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    assignments = relationship("EmployeeAssignment", back_populates="brand", cascade="all, delete-orphan")
    working_rules = relationship("ProcessWorkingRule", back_populates="brand", cascade="all, delete-orphan")
    coverage_requirements = relationship("CoverageRequirement", back_populates="brand", cascade="all, delete-orphan")


class Process(Base):
    __tablename__ = "processes"

    process_id = Column(String(20), primary_key=True)
    process_code = Column(String(20), unique=True, nullable=False)
    process_name = Column(String(120), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    default_daily_hours = Column(Numeric(5, 2), nullable=False, default=1.0)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    qualifications = relationship("EmployeeQualification", back_populates="process", cascade="all, delete-orphan")
    assignments = relationship("EmployeeAssignment", back_populates="process", cascade="all, delete-orphan")
    working_rules = relationship("ProcessWorkingRule", back_populates="process", cascade="all, delete-orphan")
    coverage_requirements = relationship("CoverageRequirement", back_populates="process", cascade="all, delete-orphan")


class EmployeeQualification(Base):
    __tablename__ = "employee_qualifications"

    qualification_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    process_id = Column(String(20), ForeignKey("processes.process_id", ondelete="CASCADE"), nullable=False)
    proficiency_level = Column(String(20), nullable=False, default="INTERMEDIATE")
    is_active = Column(Boolean, nullable=False, default=True)
    certified_on = Column(Date, nullable=True)

    # Relationships
    employee = relationship("Employee", back_populates="qualifications")
    process = relationship("Process", back_populates="qualifications")


class EmployeeAssignment(Base):
    __tablename__ = "employee_assignments"

    assignment_id = Column(String(20), primary_key=True)
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    brand_id = Column(String(20), ForeignKey("brands.brand_id", ondelete="CASCADE"), nullable=False)
    process_id = Column(String(20), ForeignKey("processes.process_id", ondelete="CASCADE"), nullable=False)
    assignment_type = Column(String(20), nullable=False, default="PRIMARY")
    priority = Column(SmallInteger, nullable=False, default=1)
    valid_from = Column(Date, nullable=False)
    valid_to = Column(Date, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)

    # Relationships
    employee = relationship("Employee", back_populates="assignments")
    brand = relationship("Brand", back_populates="assignments")
    process = relationship("Process", back_populates="assignments")
