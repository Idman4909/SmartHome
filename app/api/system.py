from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.ai.face_detection import face_detection_service
from app.ai.face_recognition import face_recognition_service
from app.api.deps import get_current_user, require_admin
from app.core.config import get_settings
from app.database.session import get_database_status, get_db
from app.models.entities import User
from app.services.assistant_service import get_assistant_status
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/system", tags=["System Status"])


@router.get("/status")
def get_system_status(_: User = Depends(get_current_user)):
    settings = get_settings()
    db_ok, dialect, db_err = get_database_status()
    return {
        "app_name": settings.APP_NAME,
        "environment": settings.ENVIRONMENT,
        "database": {
            "connected": db_ok,
            "dialect": dialect,
            "error": db_err,
        },
        "face_recognition": {
            **face_detection_service.get_status(),
            "loaded_embeddings": face_recognition_service.get_loaded_count(),
        },
        "ai_assistant": get_assistant_status(),
        "smtp_configured": settings.smtp_configured,
    }


@router.post("/warmup-ai")
def warmup_ai_engine(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    ready, detail = face_detection_service.is_ready()
    if not ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=detail,
        )
    loaded = face_recognition_service.reload_from_db(db)
    log_audit(
        db,
        "system.warmup_ai",
        "system",
        user=current_user,
        request=request,
        details={"loaded_embeddings": loaded},
    )
    return {
        "ready": True,
        "loaded_embeddings": loaded,
        "face_recognition": face_detection_service.get_status(),
    }
