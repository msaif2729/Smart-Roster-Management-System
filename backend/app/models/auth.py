from sqlalchemy import Column, String, Boolean, BigInteger, ForeignKey, DateTime, func, CheckConstraint, UniqueConstraint, Index
from sqlalchemy.orm import relationship
from app.db.base import Base


class AppUser(Base):
    __tablename__ = "app_users"

    user_id = Column(BigInteger, primary_key=True, autoincrement=True)
    username = Column(String(50), nullable=False)
    email = Column(String(255), nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(30), nullable=False, default="OPERATIONS_MANAGER")
    employee_id = Column(String(20), ForeignKey("employees.employee_id", ondelete="SET NULL"), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("role IN ('ADMIN', 'OPERATIONS_MANAGER', 'POD_LEAD')", name="chk_app_users_role"),
        UniqueConstraint("employee_id", name="uq_app_users_employee_id"),
        Index("ix_app_users_username_lower", func.lower(username), unique=True),
        Index("ix_app_users_email_lower", func.lower(email), unique=True),
    )

    # Relationships
    employee = relationship("Employee")
