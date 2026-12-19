"""
Interactive local password recovery tool for SmartHome AI administrators.
Use when SMTP is not configured or you are locked out on Windows.
Never hardcodes passwords or exposes hashes.

Usage:
  cd backend
  .venv\\Scripts\\python.exe scripts\\reset_admin_password.py
"""
import getpass
import sys
from pathlib import Path

from sqlalchemy import func

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.security import hash_password  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models.entities import User  # noqa: E402
from app.services.audit_service import log_audit  # noqa: E402


def main() -> int:
    db = SessionLocal()
    try:
        identifier = input("Enter username or email to reset: ").strip()
        if not identifier:
            print("[ERROR] Username/email cannot be empty.")
            return 1

        user = (
            db.query(User)
            .filter(
                (func.lower(User.username) == identifier.lower())
                | (func.lower(User.email) == identifier.lower())
            )
            .first()
        )
        if user is None:
            print(f"[ERROR] No user found matching '{identifier}'.")
            return 1

        print(f"Found account: username='{user.username}', email='{user.email}', role='{user.role}', active={user.is_active}")
        pw1 = getpass.getpass("Enter new password (min 8 characters): ")
        if len(pw1) < 8:
            print("[ERROR] Password must be at least 8 characters.")
            return 1
        pw2 = getpass.getpass("Confirm new password: ")
        if pw1 != pw2:
            print("[ERROR] Passwords do not match.")
            return 1

        user.password_hash = hash_password(pw1)
        user.is_active = True
        db.commit()

        log_audit(
            db,
            "auth.password_reset_cli",
            "user",
            user=user,
            resource_id=user.id,
            details={"method": "local_cli"},
        )
        print(f"[OK] Password updated securely for '{user.username}'. You can now sign in.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
