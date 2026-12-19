from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database.init_db import ensure_default_settings
from app.database.session import get_db
from app.models.entities import User
from app.schemas.schemas import SystemSettingsResponse, SystemSettingsUpdate
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/settings", tags=["System Settings"])


def _validate_hhmm(value: str) -> None:
    parts = value.split(":")
    if len(parts) != 2:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Time must use HH:MM format.")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Time values must be between 00:00 and 23:59.",
        )


@router.get("", response_model=SystemSettingsResponse)
def get_system_settings(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    settings_row = ensure_default_settings(db)
    return SystemSettingsResponse.model_validate(settings_row)


@router.put("", response_model=SystemSettingsResponse)
def update_system_settings(
    payload: SystemSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    settings_row = ensure_default_settings(db)
    update_data = payload.model_dump(exclude_unset=True)
    if update_data.get("quiet_hours_start"):
        _validate_hhmm(update_data["quiet_hours_start"])
    if update_data.get("quiet_hours_end"):
        _validate_hhmm(update_data["quiet_hours_end"])

    for field, value in update_data.items():
        if field == "webhook_url" and value is not None:
            value = value.strip() or None
        setattr(settings_row, field, value)
    settings_row.updated_by = current_user.id
    db.commit()
    db.refresh(settings_row)

    log_audit(
        db,
        "settings.update",
        "system_settings",
        user=current_user,
        resource_id=1,
        request=request,
        details={"updated_fields": sorted(update_data.keys())},
    )
    return SystemSettingsResponse.model_validate(settings_row)
