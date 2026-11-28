from pydantic import BaseModel, ConfigDict
from typing import Optional, List, Dict, Any
from datetime import datetime, date
from decimal import Decimal


class HealthResponse(BaseModel):
    status: str
    database: str
    timestamp: datetime
    table_counts: Dict[str, int]
    message: str


class EmployeeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    employee_id: str
    employee_code: str
    first_name: str
    last_name: Optional[str] = None
    email: str
    pod_id: Optional[str] = None
    employment_status: str
    employment_type: str
    daily_capacity_hours: Decimal
    weekly_capacity_hours: Decimal
    hire_date: Optional[date] = None


class PodSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pod_id: str
    pod_code: str
    pod_name: str
    lead_employee_id: Optional[str] = None
    description: Optional[str] = None
    member_count: Optional[int] = None


class BrandSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    brand_id: str
    brand_code: str
    brand_name: str
    staffing_type: str
    region_code: str
    timezone: str
    active: bool


class ProcessSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    process_id: str
    process_code: str
    process_name: str
    default_daily_hours: Decimal
    active: bool


class TableCountsResponse(BaseModel):
    total_tables: int
    counts: Dict[str, int]

