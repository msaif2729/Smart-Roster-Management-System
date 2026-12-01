from pydantic import BaseModel, Field, model_validator, field_validator
from typing import Optional, List, Literal
from datetime import date, time, datetime
from decimal import Decimal


# ============================================================================
# 1. PROCESS WORKING RULES
# ============================================================================

class ProcessWorkingRuleBase(BaseModel):
    brand_id: str = Field(..., max_length=20)
    process_id: str = Field(..., max_length=20)
    monday: bool = True
    tuesday: bool = True
    wednesday: bool = True
    thursday: bool = True
    friday: bool = True
    saturday: bool = False
    sunday: bool = False
    public_holiday_policy: Literal["WORK", "CLOSED"] = "CLOSED"
    effective_from: date
    effective_to: Optional[date] = None
    is_active: bool = True

    @model_validator(mode="after")
    def validate_effective_dates(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        return self


class ProcessWorkingRuleCreate(ProcessWorkingRuleBase):
    pass


class ProcessWorkingRuleUpdate(BaseModel):
    monday: Optional[bool] = None
    tuesday: Optional[bool] = None
    wednesday: Optional[bool] = None
    thursday: Optional[bool] = None
    friday: Optional[bool] = None
    saturday: Optional[bool] = None
    sunday: Optional[bool] = None
    public_holiday_policy: Optional[Literal["WORK", "CLOSED"]] = None
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def validate_effective_dates(self):
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        return self


class ProcessWorkingRuleResponse(ProcessWorkingRuleBase):
    working_rule_id: str
    brand_name: Optional[str] = None
    process_name: Optional[str] = None

    class Config:
        from_attributes = True


# ============================================================================
# 2. COVERAGE REQUIREMENTS
# ============================================================================

class CoverageRequirementBase(BaseModel):
    brand_id: str = Field(..., max_length=20)
    process_id: str = Field(..., max_length=20)
    minimum_staff: int = Field(default=1, ge=0)
    maximum_staff: Optional[int] = Field(default=None, ge=0)
    required_hours_per_employee: Decimal = Field(default=Decimal("1.0"), ge=0)
    effective_from: date
    effective_to: Optional[date] = None
    is_active: bool = True

    @model_validator(mode="after")
    def validate_staff_and_dates(self):
        if self.maximum_staff is not None and self.maximum_staff < self.minimum_staff:
            raise ValueError(f"maximum_staff ({self.maximum_staff}) cannot be less than minimum_staff ({self.minimum_staff})")
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        return self


class CoverageRequirementCreate(CoverageRequirementBase):
    pass


class CoverageRequirementUpdate(BaseModel):
    minimum_staff: Optional[int] = Field(default=None, ge=0)
    maximum_staff: Optional[int] = Field(default=None, ge=0)
    required_hours_per_employee: Optional[Decimal] = Field(default=None, ge=0)
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def validate_staff_and_dates(self):
        if self.minimum_staff is not None and self.maximum_staff is not None:
            if self.maximum_staff < self.minimum_staff:
                raise ValueError(f"maximum_staff ({self.maximum_staff}) cannot be less than minimum_staff ({self.minimum_staff})")
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        return self


class CoverageRequirementResponse(CoverageRequirementBase):
    coverage_requirement_id: str
    brand_name: Optional[str] = None
    process_name: Optional[str] = None

    class Config:
        from_attributes = True


# ============================================================================
# 3. PUBLIC HOLIDAYS
# ============================================================================

class PublicHolidayBase(BaseModel):
    holiday_name: str = Field(..., min_length=2, max_length=120)
    holiday_date: date
    region_code: str = Field(..., min_length=2, max_length=20)
    is_active: bool = True


class PublicHolidayCreate(PublicHolidayBase):
    pass


class PublicHolidayUpdate(BaseModel):
    holiday_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    holiday_date: Optional[date] = None
    region_code: Optional[str] = Field(default=None, min_length=2, max_length=20)
    is_active: Optional[bool] = None


class PublicHolidayResponse(PublicHolidayBase):
    holiday_id: str

    class Config:
        from_attributes = True


class PublicHolidayCSVImportResult(BaseModel):
    imported_count: int
    skipped_count: int
    errors: List[str] = []


class HolidayCalendarCompletenessResponse(BaseModel):
    year: int
    region_code: str
    holiday_count: int
    is_verified: bool
    warning_message: Optional[str] = None


# ============================================================================
# 4. WEEKLY-OFF POLICIES & GLOBAL DEFAULTS
# ============================================================================

class SchedulingDefaultsBase(BaseModel):
    default_min_offs_per_week: int = Field(default=1, ge=0, le=7)
    default_max_offs_per_week: int = Field(default=2, ge=0, le=7)
    default_weekly_off_policy_type: Literal["FLEXIBLE", "FIXED"] = "FLEXIBLE"

    @model_validator(mode="after")
    def validate_min_max_bounds(self):
        if self.default_max_offs_per_week < self.default_min_offs_per_week:
            raise ValueError(
                f"default_max_offs_per_week ({self.default_max_offs_per_week}) cannot be less than "
                f"default_min_offs_per_week ({self.default_min_offs_per_week})"
            )
        return self


class SchedulingDefaultsUpdate(BaseModel):
    default_min_offs_per_week: Optional[int] = Field(default=None, ge=0, le=7)
    default_max_offs_per_week: Optional[int] = Field(default=None, ge=0, le=7)
    default_weekly_off_policy_type: Optional[Literal["FLEXIBLE", "FIXED"]] = None

    @model_validator(mode="after")
    def validate_min_max_bounds(self):
        if (
            self.default_min_offs_per_week is not None
            and self.default_max_offs_per_week is not None
            and self.default_max_offs_per_week < self.default_min_offs_per_week
        ):
            raise ValueError(
                f"default_max_offs_per_week ({self.default_max_offs_per_week}) cannot be less than "
                f"default_min_offs_per_week ({self.default_min_offs_per_week})"
            )
        return self


class SchedulingDefaultsResponse(SchedulingDefaultsBase):
    default_id: int
    updated_at: datetime

    class Config:
        from_attributes = True


class WeeklyOffPolicyBase(BaseModel):
    employee_id: str = Field(..., max_length=20)
    offs_per_week: int = Field(default=1, ge=0, le=7)
    max_offs_per_week: Optional[int] = Field(default=None, ge=0, le=7)
    policy_type: Literal["FIXED", "FLEXIBLE"] = "FLEXIBLE"
    effective_from: date
    effective_to: Optional[date] = None
    is_active: bool = True

    @model_validator(mode="after")
    def validate_effective_dates_and_bounds(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        if self.max_offs_per_week is not None and self.max_offs_per_week < self.offs_per_week:
            raise ValueError(
                f"max_offs_per_week ({self.max_offs_per_week}) must be >= offs_per_week ({self.offs_per_week})"
            )
        return self


class WeeklyOffPolicyCreate(WeeklyOffPolicyBase):
    fixed_weekdays: Optional[List[int]] = Field(default_factory=list)  # 0=Mon, ..., 6=Sun

    @field_validator("fixed_weekdays")
    @classmethod
    def validate_fixed_weekdays(cls, v):
        if v:
            if len(set(v)) != len(v):
                raise ValueError("fixed_weekdays must not contain duplicate weekdays")
            for d in v:
                if d < 0 or d > 6:
                    raise ValueError(f"Invalid weekday {d}: must be 0 (Monday) to 6 (Sunday)")
        return v

    @model_validator(mode="after")
    def validate_policy_type_days(self):
        days = self.fixed_weekdays or []
        if self.policy_type == "FIXED":
            if len(days) == 0:
                raise ValueError("FIXED weekly-off policy requires at least one fixed_weekday")
            if len(days) != self.offs_per_week:
                raise ValueError(
                    f"FIXED weekly-off policy requires len(fixed_weekdays) ({len(days)}) == offs_per_week ({self.offs_per_week})"
                )
        elif self.policy_type == "FLEXIBLE" and len(days) > 0:
            raise ValueError("FLEXIBLE weekly-off policy cannot define fixed_weekdays")
        return self


class WeeklyOffPolicyUpdate(BaseModel):
    offs_per_week: Optional[int] = Field(default=None, ge=0, le=7)
    max_offs_per_week: Optional[int] = Field(default=None, ge=0, le=7)
    policy_type: Optional[Literal["FIXED", "FLEXIBLE"]] = None
    fixed_weekdays: Optional[List[int]] = None
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_active: Optional[bool] = None

    @field_validator("fixed_weekdays")
    @classmethod
    def validate_fixed_weekdays(cls, v):
        if v:
            if len(set(v)) != len(v):
                raise ValueError("fixed_weekdays must not contain duplicate weekdays")
            for d in v:
                if d < 0 or d > 6:
                    raise ValueError(f"Invalid weekday {d}: must be 0 (Monday) to 6 (Sunday)")
        return v

    @model_validator(mode="after")
    def validate_effective_dates_and_bounds(self):
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        if (
            self.max_offs_per_week is not None
            and self.offs_per_week is not None
            and self.max_offs_per_week < self.offs_per_week
        ):
            raise ValueError(
                f"max_offs_per_week ({self.max_offs_per_week}) must be >= offs_per_week ({self.offs_per_week})"
            )
        return self


class WeeklyOffPolicyResponse(WeeklyOffPolicyBase):
    weekly_off_policy_id: str
    employee_name: Optional[str] = None
    fixed_weekdays: List[int] = []

    class Config:
        from_attributes = True


class EffectiveWeeklyOffPolicyResponse(BaseModel):
    employee_id: str
    employee_name: Optional[str] = None
    as_of_date: date
    source: Literal["EMPLOYEE_OVERRIDE", "GLOBAL_DEFAULT"]
    weekly_off_policy_id: Optional[str] = None
    policy_type: Literal["FIXED", "FLEXIBLE"]
    min_offs_per_week: int
    max_offs_per_week: Optional[int] = None
    explicit_max_offs_per_week: Optional[int] = None
    inherited_max_from_global: bool = False
    fixed_weekdays: List[int] = []
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_active: bool = True


# ============================================================================
# 5. EMPLOYEE PREFERENCES
# ============================================================================

class EmployeePreferenceBase(BaseModel):
    employee_id: str = Field(..., max_length=20)
    preference_type: Literal["PREFERRED_OFF", "PREFERRED_WORK", "PREFERRED_SHIFT"]
    weekday: Optional[int] = Field(default=None, ge=0, le=6)
    specific_date: Optional[date] = None
    preferred_shift_id: Optional[str] = Field(default=None, max_length=20)
    preference_group_id: Optional[str] = Field(default=None, max_length=30)
    preference_rank: int = Field(default=1, ge=1, le=20)
    weight: int = Field(default=5, ge=1, le=100)
    is_active: bool = True

    @field_validator("preference_group_id")
    @classmethod
    def normalize_group_id(cls, v):
        if v is None:
            return None
        stripped = v.strip()
        return stripped or None

    @model_validator(mode="after")
    def validate_target_and_rank(self):
        if self.weekday is None and self.specific_date is None and self.preferred_shift_id is None:
            raise ValueError("At least one target (weekday, specific_date, or preferred_shift_id) must be specified.")
        if self.preference_rank > 1 and not self.preference_group_id:
            raise ValueError("preference_rank > 1 requires a non-empty preference_group_id.")
        return self


class EmployeePreferenceCreate(EmployeePreferenceBase):
    pass


class EmployeePreferenceUpdate(BaseModel):
    preference_type: Optional[Literal["PREFERRED_OFF", "PREFERRED_WORK", "PREFERRED_SHIFT"]] = None
    weekday: Optional[int] = Field(default=None, ge=0, le=6)
    specific_date: Optional[date] = None
    preferred_shift_id: Optional[str] = None
    preference_group_id: Optional[str] = Field(default=None, max_length=30)
    preference_rank: Optional[int] = Field(default=None, ge=1, le=20)
    weight: Optional[int] = Field(default=None, ge=1, le=100)
    is_active: Optional[bool] = None

    @field_validator("preference_group_id")
    @classmethod
    def normalize_group_id(cls, v):
        if v is None:
            return None
        stripped = v.strip()
        return stripped or None


class EmployeePreferenceResponse(EmployeePreferenceBase):
    preference_id: str
    employee_name: Optional[str] = None
    shift_name: Optional[str] = None

    class Config:
        from_attributes = True


# ============================================================================
# 6. LEAVE MANAGEMENT
# ============================================================================

class LeaveRequestBase(BaseModel):
    employee_id: str = Field(..., max_length=20)
    start_date: date
    end_date: date
    leave_type: Literal["PLANNED", "SICK", "EMERGENCY", "OTHER"] = "PLANNED"
    reason: Optional[str] = None

    @model_validator(mode="after")
    def validate_date_range(self):
        if self.end_date < self.start_date:
            raise ValueError(f"end_date ({self.end_date}) must be greater than or equal to start_date ({self.start_date})")
        return self


class LeaveRequestCreate(LeaveRequestBase):
    pass


class LeaveRequestUpdate(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    leave_type: Optional[Literal["PLANNED", "SICK", "EMERGENCY", "OTHER"]] = None
    reason: Optional[str] = None

    @model_validator(mode="after")
    def validate_date_range(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must be greater than or equal to start_date")
        return self


class LeaveRequestApproval(BaseModel):
    status: Optional[Literal["APPROVED", "REJECTED"]] = "REJECTED"
    reason: Optional[str] = None


class LeaveRequestResponse(BaseModel):
    leave_request_id: str
    employee_id: str
    start_date: date
    end_date: date
    leave_type: str
    status: str
    reason: Optional[str] = None
    requested_at: date
    approved_by: Optional[str] = None
    approved_by_user_id: Optional[int] = None
    decided_at: Optional[datetime] = None
    approver_snapshot: Optional[str] = None
    employee_name: Optional[str] = None
    approver_name: Optional[str] = None
    approver_username: Optional[str] = None
    approver_role: Optional[str] = None

    class Config:
        from_attributes = True


# ============================================================================
# 7. EMPLOYEE AVAILABILITY
# ============================================================================

class EmployeeAvailabilityBase(BaseModel):
    employee_id: str = Field(..., max_length=20)
    availability_date: date
    availability_status: Literal["AVAILABLE", "UNAVAILABLE"] = "UNAVAILABLE"
    reason: Optional[str] = None
    source: Literal["EMPLOYEE", "MANAGER", "SYSTEM"] = "MANAGER"


class EmployeeAvailabilityCreate(EmployeeAvailabilityBase):
    pass


class EmployeeAvailabilityUpdate(BaseModel):
    availability_status: Optional[Literal["AVAILABLE", "UNAVAILABLE"]] = None
    reason: Optional[str] = None
    source: Optional[Literal["EMPLOYEE", "MANAGER", "SYSTEM"]] = None


class EmployeeAvailabilityResponse(EmployeeAvailabilityBase):
    availability_id: str
    employee_name: Optional[str] = None

    class Config:
        from_attributes = True


# ============================================================================
# 8. COMP-OFF MANAGEMENT
# ============================================================================

class CompOffBase(BaseModel):
    employee_id: str = Field(..., max_length=20)
    comp_off_date: date
    earned_date: Optional[date] = None
    reason: Optional[str] = None


class CompOffCreate(CompOffBase):
    pass


class CompOffUpdate(BaseModel):
    comp_off_date: Optional[date] = None
    earned_date: Optional[date] = None
    reason: Optional[str] = None


class CompOffApproval(BaseModel):
    status: Optional[Literal["APPROVED", "REJECTED", "USED", "EXPIRED"]] = None
    reason: Optional[str] = None


class CompOffResponse(BaseModel):
    comp_off_id: str
    employee_id: str
    comp_off_date: date
    earned_date: Optional[date] = None
    status: str
    approved_by: Optional[str] = None
    approved_by_user_id: Optional[int] = None
    decided_at: Optional[datetime] = None
    approver_snapshot: Optional[str] = None
    reason: Optional[str] = None
    employee_name: Optional[str] = None
    approver_name: Optional[str] = None
    approver_username: Optional[str] = None
    approver_role: Optional[str] = None

    class Config:
        from_attributes = True


# ============================================================================
# 9. SHIFT MANAGEMENT
# ============================================================================

class ShiftBase(BaseModel):
    shift_code: str = Field(..., min_length=2, max_length=30)
    shift_name: str = Field(..., min_length=2, max_length=100)
    start_time: time
    end_time: time
    break_minutes: int = Field(default=0, ge=0)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_shift_duration(self):
        # Calculate duration in minutes (handles overnight shifts)
        start_m = self.start_time.hour * 60 + self.start_time.minute
        end_m = self.end_time.hour * 60 + self.end_time.minute
        if end_m <= start_m:
            span = (24 * 60 - start_m) + end_m
        else:
            span = end_m - start_m

        if span <= 0:
            raise ValueError("Shift duration must be greater than zero minutes.")
        if self.break_minutes >= span:
            raise ValueError(f"break_minutes ({self.break_minutes}) must be less than total shift duration ({span} minutes).")
        return self


class ShiftCreate(ShiftBase):
    pass


class ShiftUpdate(BaseModel):
    shift_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    start_time: Optional[time] = None
    end_time: Optional[time] = None
    break_minutes: Optional[int] = Field(default=None, ge=0)
    is_active: Optional[bool] = None


class ShiftResponse(ShiftBase):
    shift_id: str
    is_overnight: bool = False
    duration_minutes: int = 0
    work_duration_hours: Decimal = Decimal("0.00")

    class Config:
        from_attributes = True


# ============================================================================
# 10. EMPLOYEE CAPACITY MANAGEMENT
# ============================================================================

class EmployeeCapacityBase(BaseModel):
    employee_id: str = Field(..., max_length=20)
    max_hours_per_day: Decimal = Field(..., gt=0, le=24)
    max_hours_per_week: Decimal = Field(..., gt=0, le=168)
    min_rest_hours_between_shifts: Decimal = Field(default=Decimal("11.00"), ge=0, le=24)
    effective_from: date
    effective_to: Optional[date] = None

    @model_validator(mode="after")
    def validate_capacity_and_dates(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        if self.max_hours_per_day * 7 < self.max_hours_per_week:
            raise ValueError(f"max_hours_per_week ({self.max_hours_per_week}) cannot exceed 7 x max_hours_per_day ({self.max_hours_per_day * 7})")
        return self


class EmployeeCapacityCreate(EmployeeCapacityBase):
    pass


class EmployeeCapacityUpdate(BaseModel):
    max_hours_per_day: Optional[Decimal] = Field(default=None, gt=0, le=24)
    max_hours_per_week: Optional[Decimal] = Field(default=None, gt=0, le=168)
    min_rest_hours_between_shifts: Optional[Decimal] = Field(default=None, ge=0, le=24)
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None

    @model_validator(mode="after")
    def validate_effective_dates(self):
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from")
        return self


class EmployeeCapacityResponse(EmployeeCapacityBase):
    capacity_id: str
    employee_name: Optional[str] = None

    class Config:
        from_attributes = True
