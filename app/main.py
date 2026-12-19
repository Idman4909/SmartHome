import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.ai.camera_service import camera_manager
from app.ai.face_detection import face_detection_service
from app.ai.face_recognition import face_recognition_service
from app.api import (
    alerts,
    analysis,
    assistant,
    audit,
    auth,
    cameras,
    dashboard,
    events,
    notifications,
    residents,
    settings as settings_router,
    system,
    users,
)
from app.api.deps import _validate_user_from_token
from app.core.config import get_settings
from app.database.init_db import (
    ensure_default_settings,
    init_database,
    purge_old_visitor_events,
)
from app.database.session import SessionLocal, get_database_status
from app.notifications.notifier import ws_manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ws_manager.set_event_loop(asyncio.get_running_loop())
    try:
        init_database()
        db = SessionLocal()
        try:
            sys_settings = ensure_default_settings(db)
            purge_old_visitor_events(db, sys_settings.retention_days)
            face_recognition_service.reload_from_db(db)
        finally:
            db.close()

        # Eagerly load local InsightFace ONNX weights on startup if already downloaded & verified
        if get_settings().ENVIRONMENT != "test":
            ai_diag = face_detection_service.get_status()
            if ai_diag.get("model_files_present") and not ai_diag.get("ready"):
                ok, detail = face_detection_service.is_ready()
                if not ok:
                    logger.warning("InsightFace startup warmup warning: %s", detail)
    except Exception as exc:
        logger.warning("Startup DB initialization warning: %s", exc)

    yield

    camera_manager.stop_all()


app_settings = get_settings()
app = FastAPI(
    title=app_settings.APP_NAME,
    version="2.0.0",
    description="Real-Time Intelligent Home Security System with OpenCV, InsightFace ArcFace & AI Security Assistant",
    lifespan=lifespan,
)


@app.exception_handler(OperationalError)
async def sqlalchemy_operational_error_handler(_request: Request, exc: OperationalError):
    logger.error("Database operational error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": (
                f"Database ({app_settings.database_dialect}) connection unavailable. "
                "Verify DATABASE_URL in backend/.env and ensure the database server/file is accessible."
            )
        },
    )


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_generic_error_handler(_request: Request, exc: SQLAlchemyError):
    logger.error("Database error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "A database error occurred while processing the request."},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(residents.router)
app.include_router(cameras.router)
app.include_router(events.router)
app.include_router(alerts.router)
app.include_router(notifications.router)
app.include_router(audit.router)
app.include_router(assistant.router)
app.include_router(analysis.router)
app.include_router(settings_router.router)
app.include_router(dashboard.router)
app.include_router(system.router)


@app.get("/api/health")
def health_check():
    db_ok, dialect, db_err = get_database_status()
    ai_status = face_detection_service.get_status()
    return {
        "status": "ok" if db_ok else "degraded",
        "app": app_settings.APP_NAME,
        "version": "2.0.0",
        "database_connected": db_ok,
        "database_dialect": dialect,
        "database_error": db_err,
        "ai_engine_ready": ai_status["ready"],
        "ai_archive_corrupted": ai_status["archive_corrupted"],
    }


@app.websocket("/ws/events")
async def websocket_events(websocket: WebSocket, token: str = Query(...)):
    db = SessionLocal()
    try:
        _validate_user_from_token(token, db)
    except Exception:
        db.close()
        await websocket.close(code=1008)
        return
    db.close()

    await ws_manager.connect(websocket)
    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)
