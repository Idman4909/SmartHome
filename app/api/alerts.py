from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database.session import get_db
from app.models.entities import Camera, SecurityAlert, User, VisitorEvent
from app.notifications.notifier import ws_manager
from app.schemas.schemas import SecurityAlertResponse
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/alerts", tags=["Security Alerts"])


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def serialize_alert(alert: SecurityAlert, db: Session) -> SecurityAlertResponse:
    cam_name = None
    if alert.camera_id is not None:
        cam = db.query(Camera.name).filter(Camera.id == alert.camera_id).first()
        cam_name = cam[0] if cam else None

    has_snap = False
    if alert.visitor_event_id is not None:
        ev = (
            db.query(VisitorEvent.snapshot_path)
            .filter(VisitorEvent.id == alert.visitor_event_id)
            .first()
        )
        if ev and ev[0] and Path(ev[0]).exists():
            has_snap = True

    return SecurityAlertResponse(
        id=alert.id,
        visitor_event_id=alert.visitor_event_id,
        camera_id=alert.camera_id,
        camera_name=cam_name,
        alert_type=alert.alert_type,
        severity=alert.severity,
        title=alert.title,
        message=alert.message,
        is_acknowledged=alert.is_acknowledged,
        acknowledged_by=alert.acknowledged_by,
        acknowledged_at=alert.acknowledged_at,
        created_at=alert.created_at,
        has_snapshot=has_snap,
    )


@router.get("", response_model=List[SecurityAlertResponse])
def list_alerts(
    unacknowledged_only: bool = Query(default=False),
    alert_type: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(SecurityAlert)
    if unacknowledged_only:
        query = query.filter(SecurityAlert.is_acknowledged.is_(False))
    if alert_type:
        query = query.filter(SecurityAlert.alert_type == alert_type)
    if severity:
        query = query.filter(SecurityAlert.severity == severity)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(SecurityAlert.title.ilike(term), SecurityAlert.message.ilike(term))
        )
    alerts = query.order_by(SecurityAlert.created_at.desc()).limit(limit).all()
    return [serialize_alert(a, db) for a in alerts]


@router.post("/{alert_id}/acknowledge", response_model=SecurityAlertResponse)
def acknowledge_alert(
    alert_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    alert = db.query(SecurityAlert).filter(SecurityAlert.id == alert_id).first()
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found.")
    alert.is_acknowledged = True
    alert.acknowledged_by = current_user.id
    alert.acknowledged_at = utcnow()
    db.commit()
    db.refresh(alert)

    log_audit(
        db,
        "alert.acknowledge",
        "security_alert",
        user=current_user,
        resource_id=alert.id,
        request=request,
        details={"alert_type": alert.alert_type},
    )
    ws_manager.broadcast_threadsafe({"type": "alert_updated", "alert_id": alert.id})
    return serialize_alert(alert, db)


@router.post("/acknowledge-all")
def acknowledge_all_alerts(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    now = utcnow()
    updated = (
        db.query(SecurityAlert)
        .filter(SecurityAlert.is_acknowledged.is_(False))
        .update(
            {
                SecurityAlert.is_acknowledged: True,
                SecurityAlert.acknowledged_by: current_user.id,
                SecurityAlert.acknowledged_at: now,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    log_audit(
        db,
        "alert.acknowledge_all",
        "security_alert",
        user=current_user,
        request=request,
        details={"acknowledged_count": int(updated or 0)},
    )
    ws_manager.broadcast_threadsafe({"type": "alert_updated", "all": True})
    return {"acknowledged_count": int(updated or 0)}
