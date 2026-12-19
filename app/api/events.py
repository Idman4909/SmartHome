import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.api.deps import (
    get_current_user,
    get_current_user_from_header_or_query,
    require_admin,
)
from app.database.init_db import ensure_default_settings, purge_old_visitor_events
from app.database.session import get_db
from app.models.entities import Camera, Resident, User, VisitorEvent
from app.schemas.schemas import VisitorEventResponse, VisitorEventReviewRequest
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/events", tags=["Visitor Events"])


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def serialize_event(ev: VisitorEvent) -> VisitorEventResponse:
    has_snap = bool(ev.snapshot_path and Path(ev.snapshot_path).exists())
    return VisitorEventResponse(
        id=ev.id,
        camera_id=ev.camera_id,
        camera_name=ev.camera.name if ev.camera else None,
        resident_id=ev.resident_id,
        resident_name=ev.resident.full_name if ev.resident else None,
        event_type=ev.event_type,
        person_label=ev.person_label,
        similarity_score=ev.similarity_score,
        liveness_status=ev.liveness_status,
        liveness_score=ev.liveness_score,
        has_snapshot=has_snap,
        review_status=ev.review_status,
        review_notes=ev.review_notes,
        reviewed_by=ev.reviewed_by,
        reviewed_at=ev.reviewed_at,
        detected_at=ev.detected_at,
    )


@router.get("")
def list_visitor_events(
    event_type: Optional[str] = Query(default=None),
    camera_id: Optional[int] = Query(default=None),
    review_status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(VisitorEvent).options(
        joinedload(VisitorEvent.camera),
        joinedload(VisitorEvent.resident),
    )

    if event_type:
        query = query.filter(VisitorEvent.event_type == event_type)
    if camera_id is not None:
        query = query.filter(VisitorEvent.camera_id == camera_id)
    if review_status:
        query = query.filter(VisitorEvent.review_status == review_status)
    if date_from is not None:
        query = query.filter(VisitorEvent.detected_at >= date_from)
    if date_to is not None:
        query = query.filter(VisitorEvent.detected_at <= date_to)
    if search:
        term = f"%{search.strip()}%"
        query = query.outerjoin(Camera, VisitorEvent.camera_id == Camera.id).outerjoin(
            Resident, VisitorEvent.resident_id == Resident.id
        ).filter(
            or_(
                VisitorEvent.person_label.ilike(term),
                VisitorEvent.review_notes.ilike(term),
                Camera.name.ilike(term),
                Resident.full_name.ilike(term),
            )
        )

    total = query.count()
    items = (
        query.order_by(VisitorEvent.detected_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [serialize_event(ev) for ev in items],
    }


def _safe_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@router.get("/export")
def export_visitor_events_csv(
    request: Request,
    event_type: Optional[str] = Query(default=None),
    camera_id: Optional[int] = Query(default=None),
    review_status: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    query = db.query(VisitorEvent).options(
        joinedload(VisitorEvent.camera),
        joinedload(VisitorEvent.resident),
    )
    if event_type:
        query = query.filter(VisitorEvent.event_type == event_type)
    if camera_id is not None:
        query = query.filter(VisitorEvent.camera_id == camera_id)
    if review_status:
        query = query.filter(VisitorEvent.review_status == review_status)
    if date_from is not None:
        query = query.filter(VisitorEvent.detected_at >= date_from)
    if date_to is not None:
        query = query.filter(VisitorEvent.detected_at <= date_to)

    items = query.order_by(VisitorEvent.detected_at.desc()).limit(5000).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "detected_at_utc",
            "event_type",
            "person_label",
            "camera_name",
            "similarity_score",
            "liveness_status",
            "liveness_score",
            "review_status",
            "review_notes",
        ]
    )
    for ev in items:
        writer.writerow(
            [
                ev.id,
                ev.detected_at.isoformat() + "Z",
                _safe_csv_cell(ev.event_type),
                _safe_csv_cell(ev.person_label),
                _safe_csv_cell(ev.camera.name if ev.camera else "Browser / Manual"),
                "" if ev.similarity_score is None else ev.similarity_score,
                _safe_csv_cell(ev.liveness_status),
                "" if ev.liveness_score is None else ev.liveness_score,
                _safe_csv_cell(ev.review_status),
                _safe_csv_cell(ev.review_notes),
            ]
        )

    log_audit(
        db,
        "event.export_csv",
        "visitor_event",
        user=current_user,
        request=request,
        details={"rows": len(items)},
    )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="smarthome_ai_events.csv"'},
    )


@router.patch("/{event_id}/review", response_model=VisitorEventResponse)
def review_visitor_event(
    event_id: int,
    payload: VisitorEventReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    ev = (
        db.query(VisitorEvent)
        .options(joinedload(VisitorEvent.camera), joinedload(VisitorEvent.resident))
        .filter(VisitorEvent.id == event_id)
        .first()
    )
    if ev is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visitor event not found.")

    ev.review_status = payload.review_status
    ev.review_notes = payload.review_notes.strip() if payload.review_notes else None
    ev.reviewed_by = current_user.id
    ev.reviewed_at = utcnow()
    db.commit()
    db.refresh(ev)
    log_audit(
        db,
        "event.review",
        "visitor_event",
        user=current_user,
        resource_id=ev.id,
        request=request,
        details={"review_status": ev.review_status},
    )
    return serialize_event(ev)


@router.get("/{event_id}/snapshot")
def get_event_snapshot(
    event_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_header_or_query),
):
    ev = db.query(VisitorEvent).filter(VisitorEvent.id == event_id).first()
    if ev is None or not ev.snapshot_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot not available.")
    path = Path(ev.snapshot_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot file missing.")
    return FileResponse(path, media_type="image/jpeg")


@router.delete("/{event_id}")
def delete_visitor_event(
    event_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    ev = db.query(VisitorEvent).filter(VisitorEvent.id == event_id).first()
    if ev is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visitor event not found.")
    if ev.snapshot_path:
        try:
            Path(ev.snapshot_path).unlink(missing_ok=True)
        except OSError:
            pass
    db.delete(ev)
    db.commit()
    log_audit(
        db,
        "event.delete",
        "visitor_event",
        user=current_user,
        resource_id=event_id,
        request=request,
    )
    return {"message": "Visitor event deleted."}


@router.post("/purge")
def purge_expired_events(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    sys_settings = ensure_default_settings(db)
    deleted_count = purge_old_visitor_events(db, sys_settings.retention_days)
    log_audit(
        db,
        "event.purge",
        "visitor_event",
        user=current_user,
        request=request,
        details={"deleted_count": deleted_count, "retention_days": sys_settings.retention_days},
    )
    return {
        "deleted_count": deleted_count,
        "retention_days": sys_settings.retention_days,
        "message": f"Purged {deleted_count} visitor events older than {sys_settings.retention_days} days.",
    }
