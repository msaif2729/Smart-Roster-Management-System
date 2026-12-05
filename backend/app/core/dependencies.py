from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.auth import AppUser

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")


SUPPORTED_ROLES = ["ADMIN", "OPERATIONS_MANAGER"]


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> AppUser:
    """
    Retrieve and validate the currently authenticated user from JWT.
    Enforces active user policy and supported application roles.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_access_token(token)
    if payload is None:
        raise credentials_exception

    username: str = payload.get("sub")
    if username is None:
        raise credentials_exception

    user = db.query(AppUser).filter(AppUser.username == username).first()
    if user is None:
        raise credentials_exception

    # Policy Check: Inactive users cannot authenticate
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account. Contact administrator."
        )

    # Policy Check: Unsupported roles (e.g., legacy POD_LEAD accounts) cannot access endpoints
    if user.role not in SUPPORTED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Account role '{user.role}' is not supported. Contact administrator."
        )

    return user


def require_role(allowed_roles: list[str]):
    """
    Role-based access control dependency factory.
    """
    def role_checker(current_user: AppUser = Depends(get_current_user)) -> AppUser:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation not permitted. Required role: {', '.join(allowed_roles)}"
            )
        return current_user
    return role_checker


# Standardized centralized role dependencies
require_write_access = require_role(list(SUPPORTED_ROLES))
require_admin_access = require_role(["ADMIN"])
require_read_access = require_role(list(SUPPORTED_ROLES))
