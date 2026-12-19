import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.database.session import get_db
from app.models.entities import AuditLog, User
from app.schemas.schemas import AuditLogResponse

router = APIRouter(prefix="/api/audit-logs", tags=["Audit Logs"])


def _serialize_audit(entry: AuditLog) -> AuditLogResponse:
    details = None
    if entry.details_json:
        try:
            details = json.loads(entry.details_json)
        except Exception:
            details = {"raw": entry.details_json}
    return AuditLogResponse(
        id=entry.id,
        user_id=entry.user_id,
        username=entry.username,
        action=entry.action,
        resource_type=entry.resource_type,
        resource_id=entry.resource_id,
        status=entry.status,
        ip_address=entry.ip_address,
        user_agent=entry.user_agent,
        details=details,
        created_at=entry.created_at,
    )


@router.get("")
def list_audit_logs(
    search: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    resource_type: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action.ilike(f"%{action.strip()}%"))
    if resource_type:
        query = query.filter(AuditLog.resource_type == resource_type.strip())
    if status_filter:
        query = query.filter(AuditLog.status == status_filter.strip())
    if date_from is not None:
        query = query.filter(AuditLog.created_at >= date_from)
    if date_to is not None:
        query = query.filter(AuditLog.created_at <= date_to)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                AuditLog.username.ilike(term),
                AuditLog.action.ilike(term),
                AuditLog.resource_type.ilike(term),
                AuditLog.details_json.ilike(term),
                AuditLog.ip_address.ilike(term),
            )
        )

    total = query.count()
    rows = query.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_serialize_audit(r) for r in rows],
    }
