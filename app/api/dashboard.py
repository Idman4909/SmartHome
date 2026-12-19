from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.ai.face_detection import face_detection_service
from app.api.alerts import serialize_alert
from app.api.deps import get_current_user
from app.api.events import serialize_event
from app.core.config import get_settings
from app.database.session import get_db
from app.models.entities import (
    ActivityInsight,
    Camera,
    FaceEmbedding,
    Notification,
    Resident,
    SecurityAlert,
    User,
    VisitorEvent,
)
from app.schemas.schemas import DailyAnalyticsPoint, DashboardSummaryResponse
from app.services.assistant_service import get_assistant_status

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    total_residents = db.query(func.count(Resident.id)).scalar() or 0
    active_residents = (
        db.query(func.count(Resident.id)).filter(Resident.is_active.is_(True)).scalar() or 0
    )
    enrolled_face_samples = db.query(func.count(FaceEmbedding.id)).scalar() or 0

    recognized_today = (
        db.query(func.count(VisitorEvent.id))
        .filter(
            VisitorEvent.event_type == "recognized_resident",
            VisitorEvent.detected_at >= start_of_today,
        )
        .scalar()
        or 0
    )
    unknown_today = (
        db.query(func.count(VisitorEvent.id))
        .filter(
            VisitorEvent.event_type == "unknown_visitor",
            VisitorEvent.detected_at >= start_of_today,
        )
        .scalar()
        or 0
    )
    unacknowledged_alerts = (
        db.query(func.count(SecurityAlert.id))
        .filter(SecurityAlert.is_acknowledged.is_(False))
        .scalar()
        or 0
    )
    unread_notifications = (
        db.query(func.count(Notification.id))
        .filter(
            or_(Notification.user_id.is_(None), Notification.user_id == current_user.id),
            Notification.is_read.is_(False),
        )
        .scalar()
        or 0
    )
    active_insights = (
        db.query(func.count(ActivityInsight.id))
        .filter(ActivityInsight.is_dismissed.is_(False))
        .scalar()
        or 0
    )

    cameras_total = db.query(func.count(Camera.id)).scalar() or 0
    cameras_connected = (
        db.query(func.count(Camera.id)).filter(Camera.status == "connected").scalar() or 0
    )

    recent_events = (
        db.query(VisitorEvent)
        .options(joinedload(VisitorEvent.camera), joinedload(VisitorEvent.resident))
        .order_by(VisitorEvent.detected_at.desc())
        .limit(8)
        .all()
    )
    recent_alerts = (
        db.query(SecurityAlert)
        .order_by(SecurityAlert.created_at.desc())
        .limit(6)
        .all()
    )

    daily_points: list[DailyAnalyticsPoint] = []
    for days_ago in range(6, -1, -1):
        day_start = start_of_today - timedelta(days=days_ago)
        day_end = day_start + timedelta(days=1)
        rec_count = (
            db.query(func.count(VisitorEvent.id))
            .filter(
                VisitorEvent.event_type == "recognized_resident",
                VisitorEvent.detected_at >= day_start,
                VisitorEvent.detected_at < day_end,
            )
            .scalar()
            or 0
        )
        unk_count = (
            db.query(func.count(VisitorEvent.id))
            .filter(
                VisitorEvent.event_type == "unknown_visitor",
                VisitorEvent.detected_at >= day_start,
                VisitorEvent.detected_at < day_end,
            )
            .scalar()
            or 0
        )
        daily_points.append(
            DailyAnalyticsPoint(
                date=day_start.strftime("%b %d"),
                recognized=int(rec_count),
                unknown=int(unk_count),
            )
        )

    ai_engine_status = face_detection_service.get_status()
    assistant_status = get_assistant_status()
    settings = get_settings()

    return DashboardSummaryResponse(
        total_residents=int(total_residents),
        active_residents=int(active_residents),
        enrolled_face_samples=int(enrolled_face_samples),
        recognized_today=int(recognized_today),
        unknown_today=int(unknown_today),
        unacknowledged_alerts=int(unacknowledged_alerts),
        unread_notifications=int(unread_notifications),
        active_insights=int(active_insights),
        cameras_total=int(cameras_total),
        cameras_connected=int(cameras_connected),
        recent_activity=[serialize_event(ev) for ev in recent_events],
        recent_alerts=[serialize_alert(a, db) for a in recent_alerts],
        daily_analytics=daily_points,
        ai_engine_ready=bool(ai_engine_status["ready"]),
        ai_engine_name=settings.INSIGHTFACE_MODEL_NAME,
        ai_engine_status=ai_engine_status,
        ai_assistant_available=bool(assistant_status["llm_available"]),
        ai_assistant_provider=assistant_status["active_provider"],
        database_dialect=settings.database_dialect,
        safety_notice=(
            "SmartHome AI is an assistive monitoring tool. Facial recognition can make mistakes, "
            "Unknown Visitor alerts do not automatically imply a threat, and door locks are never automated."
        ),
    )
