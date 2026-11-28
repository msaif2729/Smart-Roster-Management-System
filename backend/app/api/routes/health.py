from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import text
from datetime import datetime, timezone
from app.db.session import get_db
from app.schemas.test_schemas import HealthResponse

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)):
    """
    Check the database connection and return real-time table counts from PostgreSQL.
    """
    try:
        # Check basic connection
        db.execute(text("SELECT 1"))

        # Query core master table counts
        counts = {}
        for table in ["employees", "pods", "brands", "processes", "employee_assignments", "employee_qualifications"]:
            cnt = db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
            counts[table] = cnt

        return HealthResponse(
            status="healthy",
            database="connected",
            timestamp=datetime.now(timezone.utc),
            table_counts=counts,
            message="DataStraw backend is healthy and connected to PostgreSQL datastraw_roster"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database health check failed: {str(e)}"
        )

