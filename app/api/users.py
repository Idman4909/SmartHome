from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.security import hash_password
from app.database.session import get_db
from app.models.entities import User
from app.schemas.schemas import (
    AdminResetUserPasswordRequest,
    UserCreateRequest,
    UserResponse,
    UserUpdateRequest,
)
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/users", tags=["User Management"])


def _count_active_admins(db: Session) -> int:
    return int(
        db.query(func.count(User.id))
        .filter(User.role == "admin", User.is_active.is_(True))
        .scalar()
        or 0
    )


@router.get("", response_model=List[UserResponse])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    users = db.query(User).order_by(User.created_at.asc()).all()
    return [UserResponse.model_validate(u) for u in users]


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    username_clean = payload.username.strip()
    email_clean = payload.email.strip().lower()

    conflict = (
        db.query(User)
        .filter(
            (func.lower(User.username) == username_clean.lower())
            | (func.lower(User.email) == email_clean)
        )
        .first()
    )
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that username or email already exists.",
        )

    new_user = User(
        username=username_clean,
        email=email_clean,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=payload.is_active,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    log_audit(
        db,
        "user.create",
        "user",
        user=current_user,
        resource_id=new_user.id,
        request=request,
        details={"created_username": new_user.username, "role": new_user.role},
    )
    return UserResponse.model_validate(new_user)


@router.put("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    target = db.query(User).filter(User.id == user_id).first()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    if payload.email is not None:
        email_clean = payload.email.strip().lower()
        conflict = (
            db.query(User)
            .filter(func.lower(User.email) == email_clean, User.id != user_id)
            .first()
        )
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email address is already used by another account.",
            )
        target.email = email_clean

    if payload.full_name is not None:
        target.full_name = payload.full_name.strip()

    # Protect against locking out the system by demoting/disabling the last active admin
    new_role = payload.role if payload.role is not None else target.role
    new_active = payload.is_active if payload.is_active is not None else target.is_active

    if target.role == "admin" and target.is_active and (new_role != "admin" or not new_active):
        if _count_active_admins(db) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote or disable the last active administrator account.",
            )
        if target.id == current_user.id and not new_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot disable your own currently signed-in account.",
            )

    target.role = new_role
    target.is_active = new_active
    db.commit()
    db.refresh(target)

    log_audit(
        db,
        "user.update",
        "user",
        user=current_user,
        resource_id=target.id,
        request=request,
        details={
            "target_username": target.username,
            "role": target.role,
            "is_active": target.is_active,
        },
    )
    return UserResponse.model_validate(target)


@router.post("/{user_id}/reset-password")
def admin_reset_user_password(
    user_id: int,
    payload: AdminResetUserPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    target = db.query(User).filter(User.id == user_id).first()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    target.password_hash = hash_password(payload.new_password)
    db.commit()

    log_audit(
        db,
        "user.password_reset_by_admin",
        "user",
        user=current_user,
        resource_id=target.id,
        request=request,
        details={"target_username": target.username},
    )
    return {"message": f"Password updated for user '{target.username}'."}


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own currently signed-in account.",
        )
    target = db.query(User).filter(User.id == user_id).first()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    if target.role == "admin" and target.is_active and _count_active_admins(db) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete the last active administrator account.",
        )

    username_deleted = target.username
    db.delete(target)
    db.commit()

    log_audit(
        db,
        "user.delete",
        "user",
        user=current_user,
        resource_id=user_id,
        request=request,
        details={"deleted_username": username_deleted},
    )
    return {"message": f"User '{username_deleted}' deleted."}
