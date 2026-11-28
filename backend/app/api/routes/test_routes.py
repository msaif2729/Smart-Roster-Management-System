from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import text, func
from typing import List
from app.db.session import get_db
from app.models.master import Employee, Pod, Brand, Process
from app.core.dependencies import require_read_access
from app.schemas.test_schemas import (
    EmployeeSummary,
    PodSummary,
    BrandSummary,
    ProcessSummary,
    TableCountsResponse,
)

router = APIRouter(prefix="/test", tags=["Verification"])


@router.get("/summary", response_model=TableCountsResponse)
def get_all_table_counts(db: Session = Depends(get_db)):
    """
    Query exact row counts for all 22 database tables.
    """
    tables = [
        "employees", "pods", "brands", "processes",
        "employee_qualifications", "employee_assignments",
        "process_working_rules", "coverage_requirements",
        "weekly_off_policies", "weekly_off_policy_days",
        "employee_preferences", "public_holidays",
        "employee_availability", "leave_requests", "comp_offs",
        "shifts", "employee_capacity",
        "roster_runs", "roster_assignments", "roster_conflicts",
        "roster_approvals", "roster_change_logs"
    ]
    counts = {}
    for tbl in tables:
        cnt = db.execute(text(f"SELECT count(*) FROM {tbl}")).scalar()
        counts[tbl] = cnt

    return TableCountsResponse(total_tables=len(counts), counts=counts)


@router.get("/employees", response_model=List[EmployeeSummary], dependencies=[Depends(require_read_access)])
def get_test_employees(
    limit: int = Query(default=10, le=100),
    db: Session = Depends(get_db)
):
    """
    Read real employees directly from PostgreSQL.
    """
    employees = db.query(Employee).order_by(Employee.employee_code).limit(limit).all()
    return employees


@router.get("/pods", response_model=List[PodSummary], dependencies=[Depends(require_read_access)])
def get_test_pods(db: Session = Depends(get_db)):
    """
    Read real pods with member counts directly from PostgreSQL.
    """
    pods = db.query(Pod).order_by(Pod.pod_code).all()
    result = []
    for pod in pods:
        member_cnt = db.query(func.count(Employee.employee_id)).filter(Employee.pod_id == pod.pod_id).scalar()
        result.append(
            PodSummary(
                pod_id=pod.pod_id,
                pod_code=pod.pod_code,
                pod_name=pod.pod_name,
                lead_employee_id=pod.lead_employee_id,
                description=pod.description,
                member_count=member_cnt
            )
        )
    return result


@router.get("/brands", response_model=List[BrandSummary], dependencies=[Depends(require_read_access)])
def get_test_brands(
    limit: int = Query(default=20, le=100),
    db: Session = Depends(get_db)
):
    """
    Read real brands directly from PostgreSQL.
    """
    brands = db.query(Brand).order_by(Brand.brand_code).limit(limit).all()
    return brands


@router.get("/processes", response_model=List[ProcessSummary], dependencies=[Depends(require_read_access)])
def get_test_processes(db: Session = Depends(get_db)):
    """
    Read real processes directly from PostgreSQL.
    """
    processes = db.query(Process).order_by(Process.process_code).all()
    return processes

