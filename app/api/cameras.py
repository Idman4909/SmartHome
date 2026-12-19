from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.ai.camera_service import camera_manager, probe_local_cameras
from app.ai.face_detection import face_detection_service
from app.api.deps import (
    get_current_user,
    get_current_user_from_header_or_query,
    require_admin,
)
from app.core.config import get_settings
from app.database.session import get_db
from app.models.entities import Camera, User
from app.schemas.schemas import (
    CameraCreate,
    CameraResponse,
    CameraUpdate,
    FrameAnalyzeRequest,
    FrameAnalyzeResponse,
    ProbedCamera,
)
from app.services.audit_service import log_audit
from app.services.event_service import event_processing_service

router = APIRouter(prefix="/api/cameras", tags=["Cameras"])


@router.get("/probe", response_model=List[ProbedCamera])
def probe_cameras(
    _: User = Depends(require_admin),
):
    """Discover physical local webcam devices accessible via OpenCV."""
    return [ProbedCamera(**item) for item in probe_local_cameras(max_index=4)]


@router.get("", response_model=List[CameraResponse])
def list_cameras(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    cams = db.query(Camera).order_by(Camera.id.asc()).all()
    return [CameraResponse.model_validate(c) for c in cams]


@router.post("", response_model=CameraResponse, status_code=status.HTTP_201_CREATED)
def create_camera(
    payload: CameraCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    cam = Camera(
        name=payload.name.strip(),
        source_identifier=payload.source_identifier.strip(),
        location=payload.location.strip(),
        resolution_width=payload.resolution_width,
        resolution_height=payload.resolution_height,
        fps=payload.fps,
        is_enabled=payload.is_enabled,
        is_active=False,
        status="disconnected",
    )
    db.add(cam)
    db.commit()
    db.refresh(cam)
    log_audit(
        db,
        "camera.create",
        "camera",
        user=current_user,
        resource_id=cam.id,
        request=request,
        details={"name": cam.name, "source": cam.source_identifier},
    )
    return CameraResponse.model_validate(cam)


@router.put("/{camera_id}", response_model=CameraResponse)
def update_camera(
    camera_id: int,
    payload: CameraUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if cam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")

    if payload.name is not None:
        cam.name = payload.name.strip()
    if payload.source_identifier is not None:
        cam.source_identifier = payload.source_identifier.strip()
    if payload.location is not None:
        cam.location = payload.location.strip()
    if payload.resolution_width is not None:
        cam.resolution_width = payload.resolution_width
    if payload.resolution_height is not None:
        cam.resolution_height = payload.resolution_height
    if payload.fps is not None:
        cam.fps = payload.fps
    if payload.is_enabled is not None:
        cam.is_enabled = payload.is_enabled
        if not payload.is_enabled and cam.is_active:
            camera_manager.stop_camera(cam.id)

    db.commit()
    db.refresh(cam)
    log_audit(
        db,
        "camera.update",
        "camera",
        user=current_user,
        resource_id=cam.id,
        request=request,
        details={"name": cam.name, "is_enabled": cam.is_enabled},
    )
    return CameraResponse.model_validate(cam)


@router.delete("/{camera_id}")
def delete_camera(
    camera_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if cam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
    cam_name = cam.name
    camera_manager.stop_camera(camera_id)
    db.delete(cam)
    db.commit()
    log_audit(
        db,
        "camera.delete",
        "camera",
        user=current_user,
        resource_id=camera_id,
        request=request,
        details={"name": cam_name},
    )
    return {"message": "Camera removed."}


@router.post("/{camera_id}/start", response_model=CameraResponse)
def start_camera(
    camera_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if cam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
    if not cam.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Camera is disabled. Enable it in Camera Settings before starting.",
        )

    camera_manager.start_camera(camera_id)
    db.refresh(cam)
    log_audit(db, "camera.start", "camera", user=current_user, resource_id=cam.id, request=request)
    return CameraResponse.model_validate(cam)


@router.post("/{camera_id}/stop", response_model=CameraResponse)
def stop_camera(
    camera_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if cam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")

    camera_manager.stop_camera(camera_id)
    db.refresh(cam)
    log_audit(db, "camera.stop", "camera", user=current_user, resource_id=cam.id, request=request)
    return CameraResponse.model_validate(cam)


@router.get("/{camera_id}/stream")
def stream_camera(
    camera_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user_from_header_or_query),
):
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if cam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
    worker = camera_manager.get_worker(camera_id)
    if worker is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Camera stream is not running. Start monitoring first.",
        )
    return StreamingResponse(
        camera_manager.mjpeg_generator(camera_id),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@router.post("/analyze-frame", response_model=FrameAnalyzeResponse)
def analyze_single_frame(
    payload: FrameAnalyzeRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Runs real OpenCV + InsightFace detection, recognition, and liveness on a submitted frame.
    Useful both for browser-captured webcam frames and automated testing of real recognition.
    """
    try:
        frame_bgr = face_detection_service.decode_base64_image(payload.image_base64)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    camera = None
    if payload.camera_id is not None:
        camera = db.query(Camera).filter(Camera.id == payload.camera_id).first()
        if camera is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")

    try:
        detections = event_processing_service.process_frame(
            db=db,
            frame_bgr=frame_bgr,
            camera=camera,
            record_event=payload.record_event,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    return FrameAnalyzeResponse(
        faces_detected=len(detections),
        detections=detections,
        ai_model=get_settings().INSIGHTFACE_MODEL_NAME,
        notice=(
            "Facial recognition is probabilistic and can make mistakes. "
            "Unknown Visitor detections do not automatically indicate malicious intent, "
            "and SmartHome AI never automatically unlocks doors."
        ),
    )
