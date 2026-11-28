from pydantic import BaseModel, ConfigDict, EmailStr, Field
from typing import Optional, List
from datetime import date, datetime
from decimal import Decimal


# ==============================================================================
# EMPLOYEE SCHEMAS
# ==============================================================================

class EmployeeBase(BaseModel):
    employee_code: str = Field(..., max_length=30)
    first_name: str = Field(..., max_length=80)
    last_name: Optional[str] = Field(None, max_length=80)
    email: EmailStr
    pod_id: Optional[str] = None
    employment_status: str = Field(default="ACTIVE")  # ACTIVE, INACTIVE, ON_NOTICE
    employment_type: str = Field(default="FULL_TIME")  # FULL_TIME, PART_TIME, CONTRACT
    daily_capacity_hours: Decimal = Field(default=Decimal("8.00"), gt=0)
    weekly_capacity_hours: Decimal = Field(default=Decimal("48.00"), gt=0)
    hire_date: Optional[date] = None
    notes: Optional[str] = None


class EmployeeCreate(EmployeeBase):
    pass


class EmployeeUpdate(BaseModel):
    employee_code: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[EmailStr] = None
    pod_id: Optional[str] = None
    employment_status: Optional[str] = None
    employment_type: Optional[str] = None
    daily_capacity_hours: Optional[Decimal] = None
    weekly_capacity_hours: Optional[Decimal] = None
    hire_date: Optional[date] = None
    notes: Optional[str] = None


class QualificationBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    qualification_id: str
    process_id: str
    process_code: Optional[str] = None
    process_name: Optional[str] = None
    proficiency_level: str
    is_active: bool
    certified_on: Optional[date] = None


class AssignmentBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    assignment_id: str
    brand_id: str
    brand_name: Optional[str] = None
    process_id: str
    process_code: Optional[str] = None
    assignment_type: str
    priority: int
    valid_from: date
    valid_to: Optional[date] = None
    is_active: bool
    notes: Optional[str] = None


class EmployeeResponse(EmployeeBase):
    model_config = ConfigDict(from_attributes=True)
    employee_id: str
    full_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    pod_name: Optional[str] = None


class EmployeeDetailResponse(EmployeeResponse):
    qualifications: List[QualificationBrief] = []
    assignments: List[AssignmentBrief] = []


class EmployeeListResponse(BaseModel):
    total: int
    items: List[EmployeeResponse]


# ==============================================================================
# POD SCHEMAS
# ==============================================================================

class PodBase(BaseModel):
    pod_code: str = Field(..., max_length=30)
    pod_name: str = Field(..., max_length=100)
    lead_employee_id: Optional[str] = None
    description: Optional[str] = None


class PodCreate(PodBase):
    pass


class PodUpdate(BaseModel):
    pod_code: Optional[str] = None
    pod_name: Optional[str] = None
    lead_employee_id: Optional[str] = None
    description: Optional[str] = None


class PodMemberBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    employee_id: str
    employee_code: str
    first_name: str
    last_name: Optional[str] = None
    email: str
    employment_status: str


class PodResponse(PodBase):
    model_config = ConfigDict(from_attributes=True)
    pod_id: str
    created_at: datetime
    lead_name: Optional[str] = None
    member_count: int = 0


class PodDetailResponse(PodResponse):
    members: List[PodMemberBrief] = []


# ==============================================================================
# BRAND SCHEMAS
# ==============================================================================

class BrandBase(BaseModel):
    brand_code: str = Field(..., max_length=30)
    brand_name: str = Field(..., max_length=120)
    staffing_type: str = Field(default="SINGLE_PRIMARY")  # SINGLE_PRIMARY, MULTI_PRIMARY
    region_code: str = Field(default="IN-MH", max_length=20)
    timezone: str = Field(default="Asia/Kolkata", max_length=60)
    active: bool = True
    description: Optional[str] = None


class BrandCreate(BrandBase):
    pass


class BrandUpdate(BaseModel):
    brand_code: Optional[str] = None
    brand_name: Optional[str] = None
    staffing_type: Optional[str] = None
    region_code: Optional[str] = None
    timezone: Optional[str] = None
    active: Optional[bool] = None
    description: Optional[str] = None


class BrandResponse(BrandBase):
    model_config = ConfigDict(from_attributes=True)
    brand_id: str
    created_at: datetime
    assigned_employee_count: int = 0


class BrandDetailResponse(BrandResponse):
    assignments: List[AssignmentBrief] = []


class BrandListResponse(BaseModel):
    total: int
    items: List[BrandResponse]


# ==============================================================================
# PROCESS SCHEMAS
# ==============================================================================

class ProcessBase(BaseModel):
    process_code: str = Field(..., max_length=20)
    process_name: str = Field(..., max_length=120)
    description: Optional[str] = None
    default_daily_hours: Decimal = Field(default=Decimal("1.00"), ge=0)
    active: bool = True


class ProcessCreate(ProcessBase):
    pass


class ProcessUpdate(BaseModel):
    process_code: Optional[str] = None
    process_name: Optional[str] = None
    description: Optional[str] = None
    default_daily_hours: Optional[Decimal] = None
    active: Optional[bool] = None


class ProcessResponse(ProcessBase):
    model_config = ConfigDict(from_attributes=True)
    process_id: str
    created_at: datetime
    qualified_employee_count: int = 0


# ==============================================================================
# QUALIFICATION SCHEMAS
# ==============================================================================

class QualificationCreate(BaseModel):
    employee_id: str
    process_id: str
    proficiency_level: str = "INTERMEDIATE"  # BEGINNER, INTERMEDIATE, ADVANCED
    is_active: bool = True
    certified_on: Optional[date] = None


class QualificationUpdate(BaseModel):
    proficiency_level: Optional[str] = None
    is_active: Optional[bool] = None
    certified_on: Optional[date] = None


class QualificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    qualification_id: str
    employee_id: str
    process_id: str
    process_code: Optional[str] = None
    process_name: Optional[str] = None
    proficiency_level: str
    is_active: bool
    certified_on: Optional[date] = None


# ==============================================================================
# ASSIGNMENT SCHEMAS
# ==============================================================================

class AssignmentCreate(BaseModel):
    employee_id: str
    brand_id: str
    process_id: str
    assignment_type: str = "PRIMARY"  # PRIMARY, BACKUP, TEMPORARY
    priority: int = 1
    valid_from: date
    valid_to: Optional[date] = None
    is_active: bool = True
    notes: Optional[str] = None


class AssignmentUpdate(BaseModel):
    assignment_type: Optional[str] = None
    priority: Optional[int] = None
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class AssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    assignment_id: str
    employee_id: str
    employee_name: Optional[str] = None
    brand_id: str
    brand_name: Optional[str] = None
    process_id: str
    process_code: Optional[str] = None
    assignment_type: str
    priority: int
    valid_from: date
    valid_to: Optional[date] = None
    is_active: bool
    notes: Optional[str] = None


class AssignmentListResponse(BaseModel):
    total: int
    items: List[AssignmentResponse]

