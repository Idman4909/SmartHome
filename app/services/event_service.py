import logging
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.ai.face_detection import DetectedFace, face_detection_service
from app.ai.face_recognition import RecognitionMatch, face_recognition_service
from app.core.config import get_settings
from app.database.init_db import ensure_default_settings
from app.models.entities import Camera, SecurityAlert, SystemSettings, VisitorEvent
from app.notifications.notifier import send_optional_admin_notification, ws_manager
from app.services.analysis_service import check_repeated_unknown_realtime
from app.services.audit_service import create_notification

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class EventProcessingService:
    """Processes detected faces against resident embeddings, stores events/alerts, and enforces cooldowns."""

    def __init__(self) -> None:
        self._cooldown_lock = threading.Lock()
        # key: (camera_id, person_key) -> last_recorded_monotonic_time
        self._last_recorded: Dict[Tuple[Optional[int], str], float] = {}

    def _should_record(
        self,
        camera_id: Optional[int],
        person_key: str,
        cooldown_seconds: int,
        force_record: bool = False,
    ) -> bool:
        if force_record:
            return True
        now = time.monotonic()
        key = (camera_id, person_key)
        with self._cooldown_lock:
            last_ts = self._last_recorded.get(key)
            if last_ts is not None and (now - last_ts) < max(1, cooldown_seconds):
                return False
            self._last_recorded[key] = now
            return True

    @staticmethod
    def _save_snapshot(frame_bgr: np.ndarray, prefix: str) -> str:
        settings = get_settings()
        snap_dir = Path(settings.SNAPSHOT_DIR)
        snap_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{prefix}_{utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.jpg"
        file_path = snap_dir / filename
        cv2.imwrite(str(file_path), frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        return str(file_path)

    def process_frame(
        self,
        db: Session,
        frame_bgr: np.ndarray,
        camera: Optional[Camera] = None,
        recent_kps: Optional[Deque[np.ndarray]] = None,
        force_record: bool = False,
        record_event: bool = True,
    ) -> List[Dict]:
        sys_settings: SystemSettings = ensure_default_settings(db)
        detected_faces: List[DetectedFace] = face_detection_service.detect_faces(
            frame_bgr, recent_kps=recent_kps
        )
        if not detected_faces:
            return []

        if recent_kps is not None and detected_faces[0].kps is not None:
            recent_kps.append(np.asarray(detected_faces[0].kps, dtype=np.float32))

        results: List[Dict] = []
        camera_id = camera.id if camera else None
        camera_name = camera.name if camera else "Browser / Manual Feed"

        for face in detected_faces:
            match: RecognitionMatch = face_recognition_service.match(
                face.embedding,
                threshold=sys_settings.recognition_threshold,
            )

            liveness_status = face.liveness_status if sys_settings.liveness_enabled else "not_evaluated"
            liveness_score = face.liveness_score if sys_settings.liveness_enabled else None

            if (
                sys_settings.liveness_enabled
                and liveness_score is not None
                and liveness_score < sys_settings.liveness_threshold
                and liveness_status == "passed"
            ):
                liveness_status = "uncertain"

            person_key = (
                f"resident:{match.resident_id}"
                if match.matched and match.resident_id is not None
                else "unknown_visitor"
            )
            should_store = record_event and self._should_record(
                camera_id=camera_id,
                person_key=person_key,
                cooldown_seconds=sys_settings.alert_cooldown_seconds,
                force_record=force_record,
            )

            event_id: Optional[int] = None
            alert_id: Optional[int] = None

            if should_store:
                snapshot_path: Optional[str] = None
                if match.event_type == "unknown_visitor" and sys_settings.store_unknown_snapshots:
                    snapshot_path = self._save_snapshot(frame_bgr, "unknown")
                elif match.event_type == "recognized_resident" and sys_settings.store_recognized_snapshots:
                    snapshot_path = self._save_snapshot(frame_bgr, "resident")

                event = VisitorEvent(
                    camera_id=camera_id,
                    resident_id=match.resident_id,
                    event_type=match.event_type,
                    person_label=match.resident_name,
                    similarity_score=match.similarity_score,
                    liveness_status=liveness_status,
                    liveness_score=liveness_score,
                    snapshot_path=snapshot_path,
                    review_status="unreviewed",
                    detected_at=utcnow(),
                )
                db.add(event)
                db.flush()
                event_id = event.id

                alert_obj: Optional[SecurityAlert] = None
                if match.event_type == "unknown_visitor":
                    title = f"Unknown Visitor Detected ({camera_name})"
                    msg = (
                        f"An unrecognized individual was detected at {camera_name}. "
                        "Note: Unknown Visitor does not automatically indicate malicious intent, "
                        "and facial recognition can make mistakes. Please review the event."
                    )
                    alert_obj = SecurityAlert(
                        visitor_event_id=event.id,
                        camera_id=camera_id,
                        alert_type="unknown_visitor",
                        severity="warning",
                        title=title,
                        message=msg,
                        is_acknowledged=False,
                        created_at=utcnow(),
                    )
                    db.add(alert_obj)
                    db.flush()
                    alert_id = alert_obj.id
                elif sys_settings.liveness_enabled and liveness_status == "spoof_suspected":
                    title = f"Liveness Verification Warning ({camera_name})"
                    msg = (
                        f"A face matched '{match.resident_name}' at {camera_name}, "
                        "but passive liveness checks flagged low natural motion/texture. "
                        "Please verify in person; automated checks are advisory only."
                    )
                    alert_obj = SecurityAlert(
                        visitor_event_id=event.id,
                        camera_id=camera_id,
                        alert_type="liveness_warning",
                        severity="attention",
                        title=title,
                        message=msg,
                        is_acknowledged=False,
                        created_at=utcnow(),
                    )
                    db.add(alert_obj)
                    db.flush()
                    alert_id = alert_obj.id

                db.commit()

                ws_manager.broadcast_threadsafe(
                    {
                        "type": "visitor_event",
                        "event": {
                            "id": event.id,
                            "camera_id": camera_id,
                            "camera_name": camera_name,
                            "resident_id": match.resident_id,
                            "event_type": match.event_type,
                            "person_label": match.resident_name,
                            "similarity_score": match.similarity_score,
                            "liveness_status": liveness_status,
                            "liveness_score": liveness_score,
                            "has_snapshot": bool(snapshot_path),
                            "detected_at": event.detected_at.isoformat(),
                        },
                    }
                )

                if alert_obj is not None:
                    alert_payload = {
                        "id": alert_obj.id,
                        "visitor_event_id": event.id,
                        "camera_id": camera_id,
                        "camera_name": camera_name,
                        "alert_type": alert_obj.alert_type,
                        "severity": alert_obj.severity,
                        "title": alert_obj.title,
                        "message": alert_obj.message,
                        "is_acknowledged": False,
                        "has_snapshot": bool(snapshot_path),
                        "created_at": alert_obj.created_at.isoformat(),
                    }
                    ws_manager.broadcast_threadsafe(
                        {"type": "security_alert", "alert": alert_payload}
                    )
                    create_notification(
                        db,
                        title=alert_obj.title,
                        message=alert_obj.message,
                        category="alert",
                        severity=alert_obj.severity,
                        alert_id=alert_obj.id,
                    )
                    if sys_settings.notifications_enabled:
                        send_optional_admin_notification(
                            title=alert_obj.title,
                            message=alert_obj.message,
                            email_enabled=sys_settings.email_notifications_enabled,
                            notification_email=sys_settings.notification_email,
                            webhook_url=sys_settings.webhook_url,
                            payload=alert_payload,
                        )

                if match.event_type == "unknown_visitor":
                    check_repeated_unknown_realtime(
                        db=db,
                        camera=camera,
                        sys_settings=sys_settings,
                        latest_event_id=event.id,
                    )

            results.append(
                {
                    "bbox": list(face.bbox),
                    "event_type": match.event_type,
                    "person_label": match.resident_name,
                    "resident_id": match.resident_id,
                    "similarity_score": match.similarity_score,
                    "liveness_status": liveness_status,
                    "liveness_score": liveness_score,
                    "event_id": event_id,
                    "alert_id": alert_id,
                }
            )

        return results


event_processing_service = EventProcessingService()
