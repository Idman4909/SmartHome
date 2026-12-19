import hashlib
import logging
import secrets
import smtplib
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_current_user_with_token_payload,
)
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.database.init_db import cleanup_expired_tokens
from app.database.session import get_database_status, get_db
from app.models.entities import PasswordResetToken, RevokedToken, User
from app.schemas.schemas import (
    AdminRegisterRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    ResetPasswordRequest,
    SetupStatusResponse,
    TokenResponse,
    UpdateProfileRequest,
    UserResponse,
)
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
logger = logging.getLogger(__name__)

# Simple thread-safe in-memory failed-login rate limiter (10 attempts / 5 min per IP+identifier)
_RATE_LIMIT_LOCK = threading.Lock()
_FAILED_LOGINS: dict[tuple[str, str], list[float]] = defaultdict(list)
_RATE_WINDOW_SEC = 300.0
_MAX_FAILED_ATTEMPTS = 10


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _check_login_rate_limit(ip: str, identifier: str) -> None:
    key = (ip or "unknown", identifier.lower())
    now = time.monotonic()
    with _RATE_LIMIT_LOCK:
        recent = [ts for ts in _FAILED_LOGINS[key] if (now - ts) < _RATE_WINDOW_SEC]
        _FAILED_LOGINS[key] = recent
        if len(recent) >= _MAX_FAILED_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait 5 minutes and try again.",
            )


def _record_failed_login(ip: str, identifier: str) -> None:
    key = (ip or "unknown", identifier.lower())
    now = time.monotonic()
    with _RATE_LIMIT_LOCK:
        _FAILED_LOGINS[key].append(now)


def _clear_failed_logins(ip: str, identifier: str) -> None:
    key = (ip or "unknown", identifier.lower())
    with _RATE_LIMIT_LOCK:
        _FAILED_LOGINS.pop(key, None)


def _send_reset_email(to_email: str, username: str, reset_link: str) -> bool:
    settings = get_settings()
    if not settings.smtp_configured:
        return False
    msg = EmailMessage()
    msg["Subject"] = "[SmartHome AI] Password Reset Request"
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = to_email
    msg.set_content(
        f"Hello {username},\n\n"
        f"A password reset was requested for your SmartHome AI account.\n"
        f"Open this link within {settings.RESET_TOKEN_EXPIRE_MINUTES} minutes to set a new password:\n\n"
        f"{reset_link}\n\n"
        "If you did not request this reset, you can safely ignore this email."
    )
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
        if settings.SMTP_USE_TLS:
            smtp.starttls()
        if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        smtp.send_message(msg)
    return True


@router.get("/setup-status", response_model=SetupStatusResponse)
def get_setup_status(db: Session = Depends(get_db)):
    db_ok, dialect, db_err = get_database_status()
    has_admin = False
    if db_ok:
        has_admin = (
            db.query(User.id)
            .filter(User.role == "admin", User.is_active.is_(True))
            .first()
            is not None
        )
    return SetupStatusResponse(
        has_admin=has_admin,
        database_connected=db_ok,
        database_dialect=dialect,
        database_error=db_err,
    )


@router.post("/register-admin", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register_initial_admin(
    payload: AdminRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Initial setup endpoint to create the first administrator account (no hardcoded passwords)."""
    existing_admin = db.query(User).filter(User.role == "admin").first()
    if existing_admin is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An administrator account already exists. Please log in instead.",
        )

    username_clean = payload.username.strip()
    email_clean = payload.email.strip().lower()
    existing_user = (
        db.query(User)
        .filter(
            (func.lower(User.username) == username_clean.lower())
            | (func.lower(User.email) == email_clean)
        )
        .first()
    )
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email is already registered.",
        )

    admin = User(
        username=username_clean,
        email=email_clean,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role="admin",
        is_active=True,
        last_login_at=utcnow(),
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    log_audit(
        db,
        "auth.register_initial_admin",
        "user",
        user=admin,
        resource_id=admin.id,
        request=request,
        details={"role": "admin"},
    )

    token, _, expires_at = create_access_token(admin.id, admin.username, admin.role)
    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserResponse.model_validate(admin),
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    identifier = payload.username.strip()
    client_ip = request.client.host if request.client else "unknown"
    _check_login_rate_limit(client_ip, identifier)

    user = (
        db.query(User)
        .filter(
            (func.lower(User.username) == identifier.lower())
            | (func.lower(User.email) == identifier.lower())
        )
        .first()
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        _record_failed_login(client_ip, identifier)
        log_audit(
            db,
            "auth.login_failed",
            "auth",
            username=identifier[:64],
            status="failure",
            request=request,
            details={"reason": "invalid_credentials"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username/email or password.",
        )
    if not user.is_active:
        log_audit(
            db,
            "auth.login_blocked",
            "auth",
            user=user,
            status="warning",
            request=request,
            details={"reason": "account_disabled"},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled. Contact an administrator.",
        )

    _clear_failed_logins(client_ip, identifier)
    user.last_login_at = utcnow()
    db.commit()
    db.refresh(user)
    cleanup_expired_tokens(db)

    log_audit(db, "auth.login_success", "auth", user=user, resource_id=user.id, request=request)

    token, _, expires_at = create_access_token(user.id, user.username, user.role)
    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserResponse.model_validate(user),
    )


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Generate a single-use password reset token stored strictly as SHA-256 hash.
    Raw tokens are never returned in HTTP responses; SMTP delivery or local CLI recovery is used.
    """
    settings = get_settings()
    email_clean = payload.email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == email_clean, User.is_active.is_(True)).first()

    delivery_status = "smtp_not_configured"
    if user is not None:
        # Invalidate any older unused reset tokens for this user
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        ).delete(synchronize_session=False)

        raw_token = secrets.token_urlsafe(32)
        expires_at = utcnow() + timedelta(minutes=settings.RESET_TOKEN_EXPIRE_MINUTES)
        client_ip = request.client.host if request.client else None
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=_hash_reset_token(raw_token),
                expires_at=expires_at,
                created_ip=client_ip,
                created_at=utcnow(),
            )
        )
        db.commit()

        if settings.smtp_configured:
            reset_link = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/reset-password?token={raw_token}"
            try:
                _send_reset_email(user.email, user.username, reset_link)
                delivery_status = "email_sent"
            except Exception as exc:
                logger.warning("SMTP password reset delivery failed: %s", exc)
                delivery_status = "email_delivery_failed"
        else:
            delivery_status = "smtp_not_configured"

        log_audit(
            db,
            "auth.password_reset_requested",
            "auth",
            user=user,
            resource_id=user.id,
            request=request,
            details={"delivery_status": delivery_status},
        )

    if not settings.smtp_configured:
        msg = (
            "Password reset request recorded, but SMTP email is not configured in backend/.env. "
            "To reset locally on Windows, run: python scripts/reset_admin_password.py inside backend/ "
            "or ask another administrator to reset your password in User Management."
        )
    elif delivery_status == "email_delivery_failed":
        msg = (
            "SMTP email delivery failed. Check SMTP settings in backend/.env, or use "
            "python scripts/reset_admin_password.py locally."
        )
    else:
        msg = (
            "If an active account matches that email address, a single-use password reset link "
            "has been sent."
        )

    return ForgotPasswordResponse(
        message=msg,
        smtp_configured=settings.smtp_configured,
        delivery_status=delivery_status if user is not None else (
            "email_sent" if settings.smtp_configured else "smtp_not_configured"
        ),
    )


@router.post("/reset-password")
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    token_hash = _hash_reset_token(payload.token.strip())
    record = (
        db.query(PasswordResetToken)
        .filter(PasswordResetToken.token_hash == token_hash)
        .first()
    )
    now = utcnow()
    if record is None or record.used_at is not None or record.expires_at < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user = db.query(User).filter(User.id == record.user_id, User.is_active.is_(True)).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Account associated with this token is not active.",
        )

    user.password_hash = hash_password(payload.new_password)
    record.used_at = now
    # Clear any remaining unused reset tokens for this user
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.id != record.id,
        PasswordResetToken.used_at.is_(None),
    ).delete(synchronize_session=False)
    db.commit()

    log_audit(
        db,
        "auth.password_reset_completed",
        "user",
        user=user,
        resource_id=user.id,
        request=request,
    )
    return {"message": "Password reset successfully. You may now sign in with your new password."}


@router.post("/logout")
def logout(
    request: Request,
    user_and_payload: tuple[User, dict] = Depends(get_current_user_with_token_payload),
    db: Session = Depends(get_db),
):
    user, payload = user_and_payload
    jti = payload.get("jti")
    exp = payload.get("exp")
    if jti and exp:
        exists = db.query(RevokedToken).filter(RevokedToken.jti == jti).first()
        if exists is None:
            expires_dt = datetime.fromtimestamp(int(exp), tz=timezone.utc).replace(tzinfo=None)
            db.add(RevokedToken(jti=jti, expires_at=expires_dt))
            db.commit()
    log_audit(db, "auth.logout", "auth", user=user, resource_id=user.id, request=request)
    return {"message": "Logged out successfully."}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return UserResponse.model_validate(current_user)


@router.put("/profile", response_model=UserResponse)
def update_profile(
    payload: UpdateProfileRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    normalized_email = payload.email.strip().lower()
    conflict = (
        db.query(User)
        .filter(func.lower(User.email) == normalized_email, User.id != current_user.id)
        .first()
    )
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email address is already used by another account.",
        )

    current_user.full_name = payload.full_name.strip()
    current_user.email = normalized_email
    db.commit()
    db.refresh(current_user)
    log_audit(
        db,
        "auth.profile_update",
        "user",
        user=current_user,
        resource_id=current_user.id,
        request=request,
    )
    return UserResponse.model_validate(current_user)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        log_audit(
            db,
            "auth.password_change_failed",
            "user",
            user=current_user,
            resource_id=current_user.id,
            status="failure",
            request=request,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )
    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from current password.",
        )
    current_user.password_hash = hash_password(payload.new_password)
    db.commit()
    log_audit(
        db,
        "auth.password_changed",
        "user",
        user=current_user,
        resource_id=current_user.id,
        request=request,
    )
    return {"message": "Password updated successfully."}
