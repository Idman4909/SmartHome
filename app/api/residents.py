import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import cv2
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.ai.face_detection import face_detection_service
from app.ai.face_recognition import face_recognition_service
from app.api.deps import get_current_user_from_header_or_query, require_admin
from app.core.config import get_settings
from app.core.security import BiometricCipher
from app.database.init_db import ensure_default_settings
from app.database.session import get_db
from app.models.entities import FaceEmbedding, Resident, User
from app.services.audit_service import log_audit
from app.schemas.schemas import (
    FaceEnrollResult,
    FaceSampleResponse,
    ResidentCreate,
    ResidentResponse,
    ResidentUpdate,
    WebcamCaptureRequest,
)

router = APIRouter(prefix="/api/residents", tags=["Residents"])

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/bmp",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _serialize_resident(resident: Resident) -> ResidentResponse:
    faces = [
        FaceSampleResponse(
            id=emb.id,
            resident_id=emb.resident_id,
            model_name=emb.model_name,
            quality_score=emb.quality_score,
            source_type=emb.source_type,
            created_at=emb.created_at,
            has_image=bool(emb.sample_image_path and Path(emb.sample_image_path).exists()),
        )
        for emb in resident.embeddings
    ]
    return ResidentResponse(
        id=resident.id,
        full_name=resident.full_name,
        relationship_label=resident.relationship_label,
        phone=resident.phone,
        email=resident.email,
        notes=resident.notes,
        consent_given=resident.consent_given,
        consent_timestamp=resident.consent_timestamp,
        is_active=resident.is_active,
        created_at=resident.created_at,
        updated_at=resident.updated_at,
        face_count=len(faces),
        faces=faces,
    )


def _save_face_sample_file(resident_id: int, frame_bgr) -> str:
    settings = get_settings()
    target_dir = Path(settings.FACE_SAMPLES_DIR) / f"resident_{resident_id}"
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"face_{utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.jpg"
    file_path = target_dir / filename
    cv2.imwrite(str(file_path), frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    return str(file_path)


def _enroll_frame_for_resident(
    db: Session,
    resident: Resident,
    frame_bgr,
    source_type: str,
) -> FaceEnrollResult:
    try:
        face = face_detection_service.extract_enrollment_face(frame_bgr)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    cipher = BiometricCipher()
    encrypted_vec = cipher.encrypt_embedding(face.embedding)
    sample_path = _save_face_sample_file(resident.id, frame_bgr)
    model_name = get_settings().INSIGHTFACE_MODEL_NAME

    emb_row = FaceEmbedding(
        resident_id=resident.id,
        embedding_encrypted=encrypted_vec,
        embedding_dim=int(face.embedding.size),
        model_name=model_name,
        quality_score=float(face.quality_score),
        sample_image_path=sample_path,
        source_type=source_type,
        created_at=utcnow(),
    )
    try:
        db.add(emb_row)
        db.commit()
        db.refresh(emb_row)
    except Exception:
        db.rollback()
        try:
            Path(sample_path).unlink(missing_ok=True)
        except OSError:
            pass
        raise

    face_recognition_service.reload_from_db(db)

    return FaceEnrollResult(
        face_id=emb_row.id,
        resident_id=resident.id,
        quality_score=emb_row.quality_score,
        model_name=emb_row.model_name,
        source_type=emb_row.source_type,
        message="Face detected, validated, encrypted, and enrolled successfully.",
    )


@router.get("", response_model=List[ResidentResponse])
def list_residents(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    residents = db.query(Resident).order_by(Resident.created_at.desc()).all()
    return [_serialize_resident(r) for r in residents]


@router.post("", response_model=ResidentResponse, status_code=status.HTTP_201_CREATED)
def create_resident(
    payload: ResidentCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    sys_settings = ensure_default_settings(db)
    if sys_settings.privacy_consent_required and not payload.consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Privacy consent is required before registering household biometric records.",
        )

    resident = Resident(
        full_name=payload.full_name.strip(),
        relationship_label=payload.relationship_label.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        email=payload.email.strip().lower() if payload.email else None,
        notes=payload.notes.strip() if payload.notes else None,
        consent_given=payload.consent_given,
        consent_timestamp=utcnow() if payload.consent_given else None,
        is_active=payload.is_active,
        created_by=current_user.id,
    )
    db.add(resident)
    db.commit()
    db.refresh(resident)
    log_audit(
        db,
        "resident.create",
        "resident",
        user=current_user,
        resource_id=resident.id,
        request=request,
        details={"full_name": resident.full_name, "consent_given": resident.consent_given},
    )
    return _serialize_resident(resident)


@router.get("/{resident_id}", response_model=ResidentResponse)
def get_resident(
    resident_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    resident = db.query(Resident).filter(Resident.id == resident_id).first()
    if resident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resident not found.")
    return _serialize_resident(resident)


@router.put("/{resident_id}", response_model=ResidentResponse)
def update_resident(
    resident_id: int,
    payload: ResidentUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    resident = db.query(Resident).filter(Resident.id == resident_id).first()
    if resident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resident not found.")

    if payload.full_name is not None:
        resident.full_name = payload.full_name.strip()
    if payload.relationship_label is not None:
        resident.relationship_label = payload.relationship_label.strip()
    if payload.phone is not None:
        resident.phone = payload.phone.strip() or None
    if payload.email is not None:
        resident.email = payload.email.strip().lower() or None
    if payload.notes is not None:
        resident.notes = payload.notes.strip() or None
    if payload.consent_given is not None:
        resident.consent_given = payload.consent_given
        if payload.consent_given and resident.consent_timestamp is None:
            resident.consent_timestamp = utcnow()
    if payload.is_active is not None:
        resident.is_active = payload.is_active

    db.commit()
    db.refresh(resident)
    face_recognition_service.reload_from_db(db)
    log_audit(
        db,
        "resident.update",
        "resident",
        user=current_user,
        resource_id=resident.id,
        request=request,
        details={"full_name": resident.full_name, "is_active": resident.is_active},
    )
    return _serialize_resident(resident)


@router.delete("/{resident_id}")
def delete_resident(
    resident_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    resident = db.query(Resident).filter(Resident.id == resident_id).first()
    if resident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resident not found.")
    deleted_name = resident.full_name

    # Delete face sample files on disk
    for emb in resident.embeddings:
        if emb.sample_image_path:
            try:
                p = Path(emb.sample_image_path)
                if p.exists() and p.is_file():
                    p.unlink()
            except OSError:
                pass
    sample_dir = Path(get_settings().FACE_SAMPLES_DIR) / f"resident_{resident_id}"
    if sample_dir.exists() and sample_dir.is_dir():
        try:
            for item in sample_dir.iterdir():
                item.unlink(missing_ok=True)
            sample_dir.rmdir()
        except OSError:
            pass

    db.delete(resident)
    db.commit()
    face_recognition_service.reload_from_db(db)
    log_audit(
        db,
        "resident.delete",
        "resident",
        user=current_user,
        resource_id=resident_id,
        request=request,
        details={"deleted_name": deleted_name},
    )
    return {"message": "Resident and all associated biometric embeddings deleted."}


@router.post("/{resident_id}/faces/upload", response_model=List[FaceEnrollResult])
async def upload_resident_faces(
    resident_id: int,
    request: Request,
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    resident = db.query(Resident).filter(Resident.id == resident_id).first()
    if resident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resident not found.")
    if not resident.consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Resident privacy consent must be recorded before enrolling biometrics.",
        )
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No image files provided."
        )

    results: List[FaceEnrollResult] = []
    for file in files:
        ext = Path(file.filename or "").suffix.lower()
        if ext and ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file extension '{ext}'. Allowed: JPEG, PNG, WEBP, BMP.",
            )
        if file.content_type and file.content_type.lower() not in ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported content type '{file.content_type}'.",
            )
        raw_bytes = await file.read()
        try:
            frame_bgr = face_detection_service.decode_image_bytes(raw_bytes)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        res = _enroll_frame_for_resident(db, resident, frame_bgr, source_type="upload")
        results.append(res)

    log_audit(
        db,
        "resident.face_enroll_upload",
        "face_embedding",
        user=current_user,
        resource_id=resident.id,
        request=request,
        details={"enrolled_count": len(results)},
    )
    return results


@router.post("/{resident_id}/faces/capture", response_model=FaceEnrollResult)
def capture_resident_face(
    resident_id: int,
    payload: WebcamCaptureRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    resident = db.query(Resident).filter(Resident.id == resident_id).first()
    if resident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resident not found.")
    if not resident.consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Resident privacy consent must be recorded before enrolling biometrics.",
        )

    try:
        frame_bgr = face_detection_service.decode_base64_image(payload.image_base64)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    res = _enroll_frame_for_resident(db, resident, frame_bgr, source_type="webcam")
    log_audit(
        db,
        "resident.face_enroll_webcam",
        "face_embedding",
        user=current_user,
        resource_id=resident.id,
        request=request,
        details={"face_id": res.face_id, "quality_score": res.quality_score},
    )
    return res


@router.delete("/{resident_id}/faces/{face_id}")
def delete_resident_face_sample(
    resident_id: int,
    face_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    emb = (
        db.query(FaceEmbedding)
        .filter(FaceEmbedding.id == face_id, FaceEmbedding.resident_id == resident_id)
        .first()
    )
    if emb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Face sample not found.")

    if emb.sample_image_path:
        try:
            Path(emb.sample_image_path).unlink(missing_ok=True)
        except OSError:
            pass

    db.delete(emb)
    db.commit()
    face_recognition_service.reload_from_db(db)
    log_audit(
        db,
        "resident.face_sample_delete",
        "face_embedding",
        user=current_user,
        resource_id=face_id,
        request=request,
        details={"resident_id": resident_id},
    )
    return {"message": "Face sample and biometric embedding deleted."}


@router.get("/{resident_id}/faces/{face_id}/image")
def get_face_sample_image(
    resident_id: int,
    face_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_from_header_or_query),
):
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to view biometric sample images.",
        )
    emb = (
        db.query(FaceEmbedding)
        .filter(FaceEmbedding.id == face_id, FaceEmbedding.resident_id == resident_id)
        .first()
    )
    if emb is None or not emb.sample_image_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sample image not found.")
    path = Path(emb.sample_image_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sample image missing on disk.")
    return FileResponse(path, media_type="image/jpeg")
