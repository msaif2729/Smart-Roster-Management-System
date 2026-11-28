from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.routes.health import router as health_router
from app.api.routes.test_routes import router as test_router
from app.api.routes.auth import router as auth_router
from app.api.routes.users import router as users_router
from app.api.routes.employees import router as employees_router
from app.api.routes.pods import router as pods_router
from app.api.routes.brands import router as brands_router
from app.api.routes.processes import router as processes_router
from app.api.routes.assignments import router as assignments_router

# Module 2: Scheduling Configuration Routers
from app.api.routes.working_rules import router as working_rules_router
from app.api.routes.coverage_requirements import router as coverage_requirements_router
from app.api.routes.holidays import router as holidays_router
from app.api.routes.weekly_off_policies import router as weekly_off_policies_router
from app.api.routes.employee_preferences import router as employee_preferences_router
from app.api.routes.leave_requests import router as leave_requests_router
from app.api.routes.availability import router as availability_router
from app.api.routes.comp_offs import router as comp_offs_router
from app.api.routes.shifts import router as shifts_router
from app.api.routes.employee_capacity import router as employee_capacity_router

# Module 3: Roster Generation Router
from app.api.routes.rosters import router as rosters_router

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Smart Roster Management System with CP-SAT Optimization and Real PostgreSQL Master Data",
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS configuration for Vite React Frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "*"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Module 0 & Module 1 API routers
app.include_router(health_router, prefix=settings.API_V1_STR)
app.include_router(test_router, prefix=settings.API_V1_STR)
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(users_router, prefix=settings.API_V1_STR)
app.include_router(employees_router, prefix=settings.API_V1_STR)
app.include_router(pods_router, prefix=settings.API_V1_STR)
app.include_router(brands_router, prefix=settings.API_V1_STR)
app.include_router(processes_router, prefix=settings.API_V1_STR)
app.include_router(assignments_router, prefix=settings.API_V1_STR)

# Module 2 Scheduling Configuration API routers
app.include_router(working_rules_router, prefix=settings.API_V1_STR)
app.include_router(coverage_requirements_router, prefix=settings.API_V1_STR)
app.include_router(holidays_router, prefix=settings.API_V1_STR)
app.include_router(weekly_off_policies_router, prefix=settings.API_V1_STR)
app.include_router(employee_preferences_router, prefix=settings.API_V1_STR)
app.include_router(leave_requests_router, prefix=settings.API_V1_STR)
app.include_router(availability_router, prefix=settings.API_V1_STR)
app.include_router(comp_offs_router, prefix=settings.API_V1_STR)
app.include_router(shifts_router, prefix=settings.API_V1_STR)
app.include_router(employee_capacity_router, prefix=settings.API_V1_STR)

# Module 3 Roster Generation API router
app.include_router(rosters_router, prefix=settings.API_V1_STR)


@app.get("/")
def root():
    return {
        "system": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "status": "online",
        "health_endpoint": f"{settings.API_V1_STR}/health",
        "docs": "/docs"
    }
