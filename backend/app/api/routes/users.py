from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List, Optional
from datetime import datetime
from app.db.session import get_db
from app.models.auth import AppUser
from app.core.security import hash_password
from app.core.dependencies import require_admin_access, get_current_user

router = APIRouter(prefix="/users", tags=["User Management"], dependencies=[Depends(require_admin_access)])

ALLOWED_ROLES = ["ADMIN", "OPERATIONS_MANAGER", "POD_LEAD"]


class UserResponse(BaseModel):
    user_id: int
    username: str
    email: str
    role: str
    employee_id: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CreateUserRequest(BaseModel):
    username: str
    email: EmailStr
    password: str
    role: str
    employee_id: Optional[str] = None


class UpdateUserRoleRequest(BaseModel):
    role: str


class UpdateUserStatusRequest(BaseModel):
    is_active: bool


@router.get("", response_model=List[UserResponse])
def list_users(db: Session = Depends(get_db)):
    """
    List all application users. Restricted to ADMIN role only.
    """
    users = db.query(AppUser).order_by(AppUser.user_id).all()
    return users


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(payload: CreateUserRequest, db: Session = Depends(get_db)):
    """
    Create a new application user with designated role. Restricted to ADMIN.
    """
    role_clean = payload.role.strip().upper()
    if role_clean not in ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid role '{role_clean}'. Must be one of: {', '.join(ALLOWED_ROLES)}"
        )

    if len(payload.password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long."
        )

    clean_username = payload.username.strip().lower()
    clean_email = payload.email.strip().lower()

    if db.query(AppUser).filter(func.lower(AppUser.username) == clean_username).first():
        raise HTTPException(status_code=400, detail=f"Username '{clean_username}' already exists.")

    if db.query(AppUser).filter(func.lower(AppUser.email) == clean_email).first():
        raise HTTPException(status_code=400, detail=f"Email '{clean_email}' already exists.")

    user = AppUser(
        username=clean_username,
        email=clean_email,
        hashed_password=hash_password(payload.password),
        role=role_clean,
        employee_id=payload.employee_id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.patch("/{user_id}/role", response_model=UserResponse)
def update_user_role(
    user_id: int,
    payload: UpdateUserRoleRequest,
    db: Session = Depends(get_db),
    current_admin: AppUser = Depends(get_current_user)
):
    """
    Update a user's role. Restricted to ADMIN.
    """
    role_clean = payload.role.strip().upper()
    if role_clean not in ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid role '{role_clean}'. Must be one of: {', '.join(ALLOWED_ROLES)}"
        )

    user = db.query(AppUser).filter(AppUser.user_id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    user.role = role_clean
    db.commit()
    db.refresh(user)
    return user


@router.patch("/{user_id}/status", response_model=UserResponse)
def update_user_status(
    user_id: int,
    payload: UpdateUserStatusRequest,
    db: Session = Depends(get_db),
    current_admin: AppUser = Depends(get_current_user)
):
    """
    Activate or deactivate a user account. Restricted to ADMIN.
    Prevents administrator from deactivating their own account.
    """
    if current_admin.user_id == user_id and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot deactivate their own account."
        )

    user = db.query(AppUser).filter(AppUser.user_id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    user.is_active = payload.is_active
    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_200_OK)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_admin: AppUser = Depends(get_current_user)
):
    """
    Delete a user account. Restricted to ADMIN.
    Prevents administrator from deleting their own account.
    """
    if current_admin.user_id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot delete their own account."
        )

    user = db.query(AppUser).filter(AppUser.user_id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    # Prevent deletion of accounts referenced by approval records
    from app.models.scheduling import LeaveRequest, CompOff
    has_leave_approvals = db.query(LeaveRequest).filter(LeaveRequest.approved_by_user_id == user_id).first()
    has_compoff_approvals = db.query(CompOff).filter(CompOff.approved_by_user_id == user_id).first()
    if has_leave_approvals or has_compoff_approvals:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"User '{user.username}' cannot be deleted because they are associated with existing approval records. "
                "To maintain historical audit compliance, please deactivate the user account instead."
            )
        )

    db.delete(user)
    db.commit()
    return {"status": "success", "message": f"User {user.username} deleted successfully."}

