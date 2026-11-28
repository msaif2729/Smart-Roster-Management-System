-- DataStraw Smart Roster Management System
-- PostgreSQL 14+
-- Synthetic assessment starter schema. Run schema.sql before seed_data.sql.

CREATE TABLE pods (
    pod_id VARCHAR(20) PRIMARY KEY,
    pod_code VARCHAR(30) NOT NULL UNIQUE,
    pod_name VARCHAR(100) NOT NULL UNIQUE,
    lead_employee_id VARCHAR(20),
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE employees (
    employee_id VARCHAR(20) PRIMARY KEY,
    employee_code VARCHAR(30) NOT NULL UNIQUE,
    first_name VARCHAR(80) NOT NULL,
    last_name VARCHAR(80),
    email VARCHAR(255) NOT NULL UNIQUE,
    pod_id VARCHAR(20) REFERENCES pods(pod_id) ON UPDATE CASCADE ON DELETE SET NULL,
    employment_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
        CHECK (employment_status IN ('ACTIVE','INACTIVE','ON_NOTICE')),
    employment_type VARCHAR(20) NOT NULL DEFAULT 'FULL_TIME'
        CHECK (employment_type IN ('FULL_TIME','PART_TIME','CONTRACT')),
    daily_capacity_hours NUMERIC(5,2) NOT NULL DEFAULT 8 CHECK (daily_capacity_hours > 0),
    weekly_capacity_hours NUMERIC(5,2) NOT NULL DEFAULT 48 CHECK (weekly_capacity_hours > 0),
    hire_date DATE,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE pods
ADD CONSTRAINT fk_pods_lead_employee
FOREIGN KEY (lead_employee_id) REFERENCES employees(employee_id)
ON UPDATE CASCADE ON DELETE SET NULL;

CREATE TABLE brands (
    brand_id VARCHAR(20) PRIMARY KEY,
    brand_code VARCHAR(30) NOT NULL UNIQUE,
    brand_name VARCHAR(120) NOT NULL UNIQUE,
    staffing_type VARCHAR(30) NOT NULL
        CHECK (staffing_type IN ('SINGLE_PRIMARY','MULTI_PRIMARY')),
    region_code VARCHAR(20) NOT NULL DEFAULT 'IN-MH',
    timezone VARCHAR(60) NOT NULL DEFAULT 'Asia/Kolkata',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE processes (
    process_id VARCHAR(20) PRIMARY KEY,
    process_code VARCHAR(20) NOT NULL UNIQUE,
    process_name VARCHAR(120) NOT NULL UNIQUE,
    description TEXT,
    default_daily_hours NUMERIC(5,2) NOT NULL DEFAULT 1 CHECK (default_daily_hours >= 0),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE employee_qualifications (
    qualification_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    process_id VARCHAR(20) NOT NULL REFERENCES processes(process_id) ON DELETE CASCADE,
    proficiency_level VARCHAR(20) NOT NULL DEFAULT 'INTERMEDIATE'
        CHECK (proficiency_level IN ('BEGINNER','INTERMEDIATE','ADVANCED')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    certified_on DATE,
    UNIQUE(employee_id, process_id)
);

CREATE TABLE employee_assignments (
    assignment_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    brand_id VARCHAR(20) NOT NULL REFERENCES brands(brand_id) ON DELETE CASCADE,
    process_id VARCHAR(20) NOT NULL REFERENCES processes(process_id) ON DELETE CASCADE,
    assignment_type VARCHAR(20) NOT NULL DEFAULT 'PRIMARY'
        CHECK (assignment_type IN ('PRIMARY','BACKUP','TEMPORARY')),
    priority SMALLINT NOT NULL DEFAULT 1 CHECK (priority >= 1),
    valid_from DATE NOT NULL,
    valid_to DATE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    notes TEXT,
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    UNIQUE(employee_id, brand_id, process_id, valid_from)
);

CREATE TABLE process_working_rules (
    working_rule_id VARCHAR(20) PRIMARY KEY,
    brand_id VARCHAR(20) NOT NULL REFERENCES brands(brand_id) ON DELETE CASCADE,
    process_id VARCHAR(20) NOT NULL REFERENCES processes(process_id) ON DELETE CASCADE,
    monday BOOLEAN NOT NULL DEFAULT TRUE,
    tuesday BOOLEAN NOT NULL DEFAULT TRUE,
    wednesday BOOLEAN NOT NULL DEFAULT TRUE,
    thursday BOOLEAN NOT NULL DEFAULT TRUE,
    friday BOOLEAN NOT NULL DEFAULT TRUE,
    saturday BOOLEAN NOT NULL DEFAULT FALSE,
    sunday BOOLEAN NOT NULL DEFAULT FALSE,
    public_holiday_policy VARCHAR(20) NOT NULL DEFAULT 'CLOSED'
        CHECK (public_holiday_policy IN ('WORK','CLOSED')),
    effective_from DATE NOT NULL,
    effective_to DATE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK (effective_to IS NULL OR effective_to >= effective_from),
    UNIQUE(brand_id, process_id, effective_from)
);

CREATE TABLE coverage_requirements (
    coverage_requirement_id VARCHAR(20) PRIMARY KEY,
    brand_id VARCHAR(20) NOT NULL REFERENCES brands(brand_id) ON DELETE CASCADE,
    process_id VARCHAR(20) NOT NULL REFERENCES processes(process_id) ON DELETE CASCADE,
    minimum_staff INTEGER NOT NULL DEFAULT 1 CHECK (minimum_staff >= 0),
    maximum_staff INTEGER,
    required_hours_per_employee NUMERIC(5,2) NOT NULL DEFAULT 1 CHECK (required_hours_per_employee >= 0),
    effective_from DATE NOT NULL,
    effective_to DATE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK (maximum_staff IS NULL OR maximum_staff >= minimum_staff),
    CHECK (effective_to IS NULL OR effective_to >= effective_from),
    UNIQUE(brand_id, process_id, effective_from)
);

CREATE TABLE weekly_off_policies (
    weekly_off_policy_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    offs_per_week SMALLINT NOT NULL DEFAULT 1 CHECK (offs_per_week BETWEEN 0 AND 7),
    policy_type VARCHAR(20) NOT NULL DEFAULT 'FLEXIBLE'
        CHECK (policy_type IN ('FIXED','FLEXIBLE')),
    effective_from DATE NOT NULL,
    effective_to DATE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

CREATE TABLE weekly_off_policy_days (
    weekly_off_policy_day_id BIGSERIAL PRIMARY KEY,
    weekly_off_policy_id VARCHAR(20) NOT NULL REFERENCES weekly_off_policies(weekly_off_policy_id) ON DELETE CASCADE,
    weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    UNIQUE(weekly_off_policy_id, weekday)
);

CREATE TABLE employee_preferences (
    preference_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    preference_type VARCHAR(30) NOT NULL
        CHECK (preference_type IN ('PREFERRED_OFF','PREFERRED_WORK','PREFERRED_SHIFT')),
    weekday SMALLINT CHECK (weekday BETWEEN 0 AND 6),
    specific_date DATE,
    preferred_shift_id VARCHAR(20),
    weight SMALLINT NOT NULL DEFAULT 5 CHECK (weight BETWEEN 1 AND 100),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK (weekday IS NOT NULL OR specific_date IS NOT NULL OR preferred_shift_id IS NOT NULL)
);

CREATE TABLE public_holidays (
    holiday_id VARCHAR(20) PRIMARY KEY,
    holiday_name VARCHAR(120) NOT NULL,
    holiday_date DATE NOT NULL,
    region_code VARCHAR(20) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE(holiday_date, region_code)
);

CREATE TABLE employee_availability (
    availability_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    availability_date DATE NOT NULL,
    availability_status VARCHAR(20) NOT NULL
        CHECK (availability_status IN ('AVAILABLE','UNAVAILABLE')),
    reason TEXT,
    source VARCHAR(20) NOT NULL DEFAULT 'MANAGER'
        CHECK (source IN ('EMPLOYEE','MANAGER','SYSTEM')),
    UNIQUE(employee_id, availability_date)
);

CREATE TABLE leave_requests (
    leave_request_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    leave_type VARCHAR(20) NOT NULL
        CHECK (leave_type IN ('PLANNED','SICK','EMERGENCY','OTHER')),
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
    reason TEXT,
    requested_at DATE NOT NULL DEFAULT CURRENT_DATE,
    approved_by VARCHAR(20) REFERENCES employees(employee_id) ON DELETE SET NULL,
    CHECK (end_date >= start_date)
);

CREATE TABLE comp_offs (
    comp_off_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    comp_off_date DATE NOT NULL,
    earned_date DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','APPROVED','REJECTED','USED','EXPIRED')),
    approved_by VARCHAR(20) REFERENCES employees(employee_id) ON DELETE SET NULL,
    reason TEXT,
    UNIQUE(employee_id, comp_off_date)
);

CREATE TABLE shifts (
    shift_id VARCHAR(20) PRIMARY KEY,
    shift_code VARCHAR(30) NOT NULL UNIQUE,
    shift_name VARCHAR(100) NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    break_minutes INTEGER NOT NULL DEFAULT 0 CHECK (break_minutes >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

ALTER TABLE employee_preferences
ADD CONSTRAINT fk_employee_preferences_shift
FOREIGN KEY (preferred_shift_id) REFERENCES shifts(shift_id) ON DELETE SET NULL;

CREATE TABLE employee_capacity (
    capacity_id VARCHAR(20) PRIMARY KEY,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    max_hours_per_day NUMERIC(5,2) NOT NULL CHECK (max_hours_per_day > 0),
    max_hours_per_week NUMERIC(5,2) NOT NULL CHECK (max_hours_per_week > 0),
    min_rest_hours_between_shifts NUMERIC(5,2) NOT NULL DEFAULT 11,
    effective_from DATE NOT NULL,
    effective_to DATE,
    CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

CREATE TABLE roster_runs (
    roster_run_id BIGSERIAL PRIMARY KEY,
    roster_name VARCHAR(150) NOT NULL,
    roster_month DATE NOT NULL,
    mode VARCHAR(20) NOT NULL CHECK (mode IN ('STRICT','DIAGNOSTIC')),
    status VARCHAR(30) NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT','GENERATING','FEASIBLE','OPTIMAL','INFEASIBLE','FAILED','PUBLISHED','SUPERSEDED')),
    solver_status VARCHAR(30),
    objective_value NUMERIC(18,4),
    solver_time_seconds NUMERIC(10,3),
    created_by VARCHAR(20) REFERENCES employees(employee_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ,
    notes TEXT,
    CHECK (EXTRACT(DAY FROM roster_month) = 1)
);

CREATE TABLE roster_assignments (
    roster_assignment_id BIGSERIAL PRIMARY KEY,
    roster_run_id BIGINT NOT NULL REFERENCES roster_runs(roster_run_id) ON DELETE CASCADE,
    employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id),
    brand_id VARCHAR(20) NOT NULL REFERENCES brands(brand_id),
    process_id VARCHAR(20) NOT NULL REFERENCES processes(process_id),
    work_date DATE NOT NULL,
    shift_id VARCHAR(20) REFERENCES shifts(shift_id) ON DELETE SET NULL,
    assignment_status VARCHAR(20) NOT NULL DEFAULT 'WORK'
        CHECK (assignment_status IN ('WORK','WEEKLY_OFF','LEAVE','COMP_OFF','HOLIDAY')),
    assigned_hours NUMERIC(5,2) NOT NULL DEFAULT 0 CHECK (assigned_hours >= 0),
    is_manual_override BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(roster_run_id, employee_id, brand_id, process_id, work_date, shift_id)
);

CREATE TABLE roster_conflicts (
    conflict_id BIGSERIAL PRIMARY KEY,
    roster_run_id BIGINT NOT NULL REFERENCES roster_runs(roster_run_id) ON DELETE CASCADE,
    conflict_code VARCHAR(50) NOT NULL,
    severity VARCHAR(20) NOT NULL CHECK (severity IN ('INFO','WARNING','ERROR','CRITICAL')),
    brand_id VARCHAR(20) REFERENCES brands(brand_id) ON DELETE SET NULL,
    process_id VARCHAR(20) REFERENCES processes(process_id) ON DELETE SET NULL,
    employee_id VARCHAR(20) REFERENCES employees(employee_id) ON DELETE SET NULL,
    conflict_date DATE,
    required_value NUMERIC(10,2),
    actual_value NUMERIC(10,2),
    message TEXT NOT NULL,
    resolution_status VARCHAR(20) NOT NULL DEFAULT 'OPEN'
        CHECK (resolution_status IN ('OPEN','ACKNOWLEDGED','RESOLVED','WAIVED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE roster_approvals (
    approval_id BIGSERIAL PRIMARY KEY,
    roster_run_id BIGINT NOT NULL REFERENCES roster_runs(roster_run_id) ON DELETE CASCADE,
    approver_employee_id VARCHAR(20) NOT NULL REFERENCES employees(employee_id),
    approval_role VARCHAR(30) NOT NULL CHECK (approval_role IN ('POD_LEAD','OPERATIONS_MANAGER')),
    decision VARCHAR(20) NOT NULL CHECK (decision IN ('PENDING','APPROVED','REJECTED')),
    comments TEXT,
    decided_at TIMESTAMPTZ,
    UNIQUE(roster_run_id, approver_employee_id, approval_role)
);

CREATE TABLE roster_change_logs (
    change_log_id BIGSERIAL PRIMARY KEY,
    roster_run_id BIGINT NOT NULL REFERENCES roster_runs(roster_run_id) ON DELETE CASCADE,
    changed_by VARCHAR(20) REFERENCES employees(employee_id) ON DELETE SET NULL,
    change_type VARCHAR(30) NOT NULL
        CHECK (change_type IN ('MANUAL_EDIT','LEAVE_CHANGE','REGENERATION','APPROVAL','PUBLISH','OTHER')),
    entity_type VARCHAR(50) NOT NULL,
    entity_id VARCHAR(50),
    before_data JSONB,
    after_data JSONB,
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_assignments_employee_dates ON employee_assignments(employee_id, valid_from, valid_to);
CREATE INDEX idx_assignments_brand_process ON employee_assignments(brand_id, process_id, is_active);
CREATE INDEX idx_working_rules_lookup ON process_working_rules(brand_id, process_id, effective_from, effective_to);
CREATE INDEX idx_coverage_lookup ON coverage_requirements(brand_id, process_id, effective_from, effective_to);
CREATE INDEX idx_leave_employee_dates ON leave_requests(employee_id, start_date, end_date, status);
CREATE INDEX idx_availability_employee_date ON employee_availability(employee_id, availability_date);
CREATE INDEX idx_roster_assignments_date ON roster_assignments(roster_run_id, work_date);
CREATE INDEX idx_roster_assignments_employee ON roster_assignments(roster_run_id, employee_id, work_date);
CREATE INDEX idx_conflicts_roster ON roster_conflicts(roster_run_id, severity, resolution_status);
