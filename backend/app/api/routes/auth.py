from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import Optional
from app.db.session import get_db
from app.models.auth import AppUser
from app.core.security import verify_password, create_access_token
from app.core.dependencies import get_current_user, SUPPORTED_ROLES

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    user_id: int
    username: str
    email: str
    role: str
    employee_id: Optional[str] = None
    is_active: bool


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    """
    Authenticate with username and password. Returns a signed JWT token.
    Enforces case-insensitive username lookup and checks user active status.
    Role is strictly loaded from PostgreSQL database, never trusted from client.
    """
    username_clean = payload.username.strip().lower()
    user = db.query(AppUser).filter(func.lower(AppUser.username) == username_clean).first()

    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Inactive check
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive. Please contact an administrator."
        )

    # Reject unsupported legacy roles (e.g. POD_LEAD)
    if user.role not in SUPPORTED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Account role '{user.role}' is no longer supported. Please contact an administrator."
        )

    token = create_access_token(subject=user.username, role=user.role)

    return LoginResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse(
            user_id=user.user_id,
            username=user.username,
            email=user.email,
            role=user.role,
            employee_id=user.employee_id,
            is_active=user.is_active,
        )
    )


@router.get("/me", response_model=UserResponse)
def get_current_user_profile(current_user: AppUser = Depends(get_current_user)):
    """
    Retrieve the authenticated user's profile and active permissions.
    """
    return UserResponse(
        user_id=current_user.user_id,
        username=current_user.username,
        email=current_user.email,
        role=current_user.role,
        employee_id=current_user.employee_id,
        is_active=current_user.is_active,
    )
