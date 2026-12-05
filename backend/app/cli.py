"""
DataStraw Administrative CLI
Secure bootstrap and management of system administrators and application users.
Never logs or prints plaintext passwords.
"""

import sys
import argparse
import getpass
from sqlalchemy import func
from app.db.session import SessionLocal
from app.models.auth import AppUser
from app.core.security import hash_password
from app.core.dependencies import SUPPORTED_ROLES


def cmd_create_admin(args):
    """
    Securely create or update the system administrator account.
    Prevents accidental duplicate administrator accounts.
    """
    username = (args.username or "admin").strip().lower()
    email = (args.email or "admin@datastraw.in").strip().lower()

    password = args.password
    if not password:
        password = getpass.getpass("Enter administrator password (min 8 chars): ")
        password_confirm = getpass.getpass("Confirm administrator password: ")
        if password != password_confirm:
            print("[ERROR] Passwords do not match. Aborting.", file=sys.stderr)
            sys.exit(1)

    if len(password) < 8:
        print("[ERROR] Password must be at least 8 characters long.", file=sys.stderr)
        sys.exit(1)

    db = SessionLocal()
    try:
        # Check if an administrator already exists
        existing_admin = db.query(AppUser).filter(AppUser.role == "ADMIN").first()
        if existing_admin and not args.force:
            print(
                f"[WARNING] An administrator already exists (user_id={existing_admin.user_id}, username='{existing_admin.username}').\n"
                "Use --force to update the administrator password.",
                file=sys.stderr,
            )
            sys.exit(1)

        # Check for existing user by username or email
        user_by_name = db.query(AppUser).filter(func.lower(AppUser.username) == username).first()
        user_by_email = db.query(AppUser).filter(func.lower(AppUser.email) == email).first()

        target_user = user_by_name or user_by_email or existing_admin

        if target_user:
            target_user.username = username
            target_user.email = email
            target_user.hashed_password = hash_password(password)
            target_user.role = "ADMIN"
            target_user.is_active = True
            db.commit()
            print(f"[SUCCESS] Administrator '{username}' (ID: {target_user.user_id}) updated successfully.")
        else:
            new_admin = AppUser(
                username=username,
                email=email,
                hashed_password=hash_password(password),
                role="ADMIN",
                is_active=True,
            )
            db.add(new_admin)
            db.commit()
            db.refresh(new_admin)
            print(f"[SUCCESS] Initial Administrator '{username}' (ID: {new_admin.user_id}) created successfully.")

    except Exception as e:
        db.rollback()
        print(f"[ERROR] Database operation failed: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        db.close()


def cmd_list_users(args):
    """
    List all registered application users and roles.
    """
    db = SessionLocal()
    try:
        users = db.query(AppUser).order_by(AppUser.user_id).all()
        print("\n" + "=" * 70)
        print(f"{'ID':<6} {'Username':<18} {'Role':<22} {'Active':<8} {'Email'}")
        print("=" * 70)
        for u in users:
            print(f"{u.user_id:<6} {u.username:<18} {u.role:<22} {str(u.is_active):<8} {u.email}")
        print("=" * 70)
        print(f"Total Users: {len(users)}\n")
    finally:
        db.close()


def cmd_create_user(args):
    """
    Create a new application user with a designated role.
    """
    username = args.username.strip().lower()
    email = args.email.strip().lower()
    role = args.role.strip().upper()

    if role not in SUPPORTED_ROLES:
        print(
            f"[ERROR] Invalid role '{role}'. Must be one of: {', '.join(SUPPORTED_ROLES)}.",
            file=sys.stderr,
        )
        sys.exit(1)

    password = args.password
    if not password:
        password = getpass.getpass(f"Enter password for {username} (min 8 chars): ")

    if len(password) < 8:
        print("[ERROR] Password must be at least 8 characters long.", file=sys.stderr)
        sys.exit(1)

    db = SessionLocal()
    try:
        if db.query(AppUser).filter(func.lower(AppUser.username) == username).first():
            print(f"[ERROR] Username '{username}' already exists.", file=sys.stderr)
            sys.exit(1)
        if db.query(AppUser).filter(func.lower(AppUser.email) == email).first():
            print(f"[ERROR] Email '{email}' already exists.", file=sys.stderr)
            sys.exit(1)

        user = AppUser(
            username=username,
            email=email,
            hashed_password=hash_password(password),
            role=role,
            employee_id=args.employee_id,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        print(f"[SUCCESS] User '{username}' created with role '{role}' (ID: {user.user_id}).")
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description="DataStraw Identity & Access Management CLI")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # create-admin
    p_admin = subparsers.add_parser("create-admin", help="Bootstrap initial administrator account")
    p_admin.add_argument("--username", help="Administrator username (default: admin)")
    p_admin.add_argument("--email", help="Administrator email (default: admin@datastraw.in)")
    p_admin.add_argument("--password", help="Administrator password (prompted securely if omitted)")
    p_admin.add_argument("--force", action="store_true", help="Force overwrite existing administrator password")

    # list-users
    subparsers.add_parser("list-users", help="List all application users")

    # create-user
    p_user = subparsers.add_parser("create-user", help="Create an application user")
    p_user.add_argument("--username", required=True, help="Username")
    p_user.add_argument("--email", required=True, help="Email address")
    p_user.add_argument("--role", required=True, choices=list(SUPPORTED_ROLES), help="User role")
    p_user.add_argument("--employee-id", help="Linked employee ID (optional)")
    p_user.add_argument("--password", help="Password (prompted securely if omitted)")

    args = parser.parse_args()
    if args.command == "create-admin":
        cmd_create_admin(args)
    elif args.command == "list-users":
        cmd_list_users(args)
    elif args.command == "create-user":
        cmd_create_user(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()

