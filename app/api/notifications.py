from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database.session import get_db
from app.models.entities import Notification, User
from app.schemas.schemas import NotificationResponse

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@router.get("")
def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=60, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    base_query = db.query(Notification).filter(
        or_(Notification.user_id.is_(None), Notification.user_id == current_user.id)
    )
    unread_count = base_query.filter(Notification.is_read.is_(False)).count()
    query = base_query
    if unread_only:
        query = query.filter(Notification.is_read.is_(False))
    items = query.order_by(Notification.created_at.desc()).limit(limit).all()
    return {
        "unread_count": int(unread_count),
        "items": [NotificationResponse.model_validate(n) for n in items],
    }


@router.post("/{notification_id}/read", response_model=NotificationResponse)
def mark_notification_read(
    notification_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    notif = (
        db.query(Notification)
        .filter(
            Notification.id == notification_id,
            or_(Notification.user_id.is_(None), Notification.user_id == current_user.id),
        )
        .first()
    )
    if notif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found."
        )
    notif.is_read = True
    notif.read_at = utcnow()
    db.commit()
    db.refresh(notif)
    return NotificationResponse.model_validate(notif)


@router.post("/read-all")
def mark_all_notifications_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    now = utcnow()
    updated = (
        db.query(Notification)
        .filter(
            or_(Notification.user_id.is_(None), Notification.user_id == current_user.id),
            Notification.is_read.is_(False),
        )
        .update({Notification.is_read: True, Notification.read_at: now}, synchronize_session=False)
    )
    db.commit()
    return {"marked_read": int(updated or 0)}


@router.delete("/{notification_id}")
def delete_notification(
    notification_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    notif = db.query(Notification).filter(Notification.id == notification_id).first()
    if notif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found."
        )
    db.delete(notif)
    db.commit()
    return {"message": "Notification deleted."}
