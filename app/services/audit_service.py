import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.models.entities import AuditLog, Notification, User
from app.notifications.notifier import ws_manager

logger = logging.getLogger(__name__)

_SENSITIVE_KEY_PARTS = ("password", "secret", "token", "api_key", "apikey", "authorization", "embedding")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _scrub_details(details: Optional[Dict[str, Any]]) -> Optional[str]:
    if not details:
        return None
    cleaned: Dict[str, Any] = {}
    for k, v in details.items():
        if any(part in str(k).lower() for part in _SENSITIVE_KEY_PARTS):
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, (str, int, float, bool)) or v is None:
            cleaned[k] = v
        elif isinstance(v, (list, dict)):
            cleaned[k] = v
        else:
            cleaned[k] = str(v)
    try:
        return json.dumps(cleaned, default=str)[:4000]
    except Exception:
        return None


def extract_client_meta(request: Optional[Request]) -> tuple[Optional[str], Optional[str]]:
    if request is None:
        return None, None
    ip = None
    if request.client and request.client.host:
        ip = request.client.host[:64]
    ua = request.headers.get("user-agent")
    if ua:
        ua = ua[:255]
    return ip, ua


def log_audit(
    db: Session,
    action: str,
    resource_type: str,
    *,
    user: Optional[User] = None,
    username: Optional[str] = None,
    resource_id: Optional[Any] = None,
    status: str = "success",
    request: Optional[Request] = None,
    details: Optional[Dict[str, Any]] = None,
    commit: bool = True,
) -> Optional[AuditLog]:
    """Write a security audit trail entry without ever throwing or logging secrets."""
    try:
        ip, ua = extract_client_meta(request)
        entry = AuditLog(
            user_id=user.id if user else None,
            username=(user.username if user else username),
            action=action[:80],
            resource_type=resource_type[:64],
            resource_id=str(resource_id)[:64] if resource_id is not None else None,
            status=status[:24],
            ip_address=ip,
            user_agent=ua,
            details_json=_scrub_details(details),
            created_at=utcnow(),
        )
        db.add(entry)
        if commit:
            db.commit()
            db.refresh(entry)
        else:
            db.flush()
        return entry
    except Exception as exc:
        logger.warning("Failed to record audit log (%s): %s", action, exc)
        if commit:
            try:
                db.rollback()
            except Exception:
                pass
        return None


def create_notification(
    db: Session,
    title: str,
    message: str,
    *,
    category: str = "alert",
    severity: str = "warning",
    user_id: Optional[int] = None,
    alert_id: Optional[int] = None,
    commit: bool = True,
    broadcast: bool = True,
) -> Optional[Notification]:
    """Persist a notification record and optionally push it over WebSockets."""
    try:
        notif = Notification(
            user_id=user_id,
            alert_id=alert_id,
            title=title[:180],
            message=message,
            category=category[:32],
            severity=severity[:24],
            is_read=False,
            created_at=utcnow(),
        )
        db.add(notif)
        if commit:
            db.commit()
            db.refresh(notif)
        else:
            db.flush()

        if broadcast:
            ws_manager.broadcast_threadsafe(
                {
                    "type": "notification",
                    "notification": {
                        "id": notif.id,
                        "user_id": notif.user_id,
                        "alert_id": notif.alert_id,
                        "title": notif.title,
                        "message": notif.message,
                        "category": notif.category,
                        "severity": notif.severity,
                        "is_read": notif.is_read,
                        "created_at": notif.created_at.isoformat(),
                    },
                }
            )
        return notif
    except Exception as exc:
        logger.warning("Failed to create notification (%s): %s", title, exc)
        if commit:
            try:
                db.rollback()
            except Exception:
                pass
        return None
