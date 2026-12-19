import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Deque, Dict, Generator, List, Optional

import cv2
import numpy as np

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.entities import Camera, SecurityAlert
from app.notifications.notifier import ws_manager
from app.services.audit_service import create_notification
from app.services.event_service import event_processing_service

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _open_video_capture(source_identifier: str, width: int, height: int, fps: int) -> cv2.VideoCapture:
    source: int | str
    if source_identifier.strip().isdigit():
        source = int(source_identifier.strip())
    else:
        source = source_identifier.strip()

    if isinstance(source, int) and os.name == "nt":
        cap = cv2.VideoCapture(source, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(source)
    else:
        cap = cv2.VideoCapture(source)

    if cap.isOpened():
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, fps)
    return cap


def probe_local_cameras(max_index: int = 4) -> List[Dict]:
    """Probe physical camera indices available to OpenCV on this machine."""
    found: List[Dict] = []
    for idx in range(max_index):
        cap = None
        try:
            if os.name == "nt":
                cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
                if not cap.isOpened():
                    cap.release()
                    cap = cv2.VideoCapture(idx)
            else:
                cap = cv2.VideoCapture(idx)

            if cap is not None and cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None:
                    h, w = frame.shape[:2]
                    found.append(
                        {
                            "index": idx,
                            "name": f"Webcam Device #{idx}",
                            "available": True,
                            "width": int(w),
                            "height": int(h),
                        }
                    )
        except Exception as exc:
            logger.debug("Camera probe index %d failed: %s", idx, exc)
        finally:
            if cap is not None:
                cap.release()
    return found


class CameraStreamWorker:
    """Manages one live OpenCV camera capture + AI face recognition loop."""

    def __init__(self, camera_id: int) -> None:
        self.camera_id = camera_id
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._frame_lock = threading.Lock()
        self._latest_jpeg: Optional[bytes] = None
        self._latest_raw_bgr: Optional[np.ndarray] = None
        self._latest_detections: List[Dict] = []
        self._recent_kps: Deque[np.ndarray] = deque(maxlen=10)
        self._last_error: Optional[str] = None
        self._status: str = "disconnected"

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name=f"camera-worker-{self.camera_id}", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._update_camera_db_state(status="disconnected", is_active=False, last_error=None)

    def get_latest_jpeg(self) -> Optional[bytes]:
        with self._frame_lock:
            return self._latest_jpeg

    def get_latest_raw_frame(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            return None if self._latest_raw_bgr is None else self._latest_raw_bgr.copy()

    def _update_camera_db_state(
        self,
        status: str,
        is_active: bool,
        last_error: Optional[str],
        create_error_alert: bool = False,
    ) -> None:
        self._status = status
        self._last_error = last_error
        db = SessionLocal()
        try:
            cam = db.query(Camera).filter(Camera.id == self.camera_id).first()
            if cam is None:
                return
            cam.status = status
            cam.is_active = is_active
            cam.last_error = last_error
            if status == "connected":
                cam.last_frame_at = utcnow()
            created_alert = None
            if create_error_alert and last_error:
                created_alert = SecurityAlert(
                    camera_id=cam.id,
                    alert_type="camera_error",
                    severity="warning",
                    title=f"Camera Connection Error ({cam.name})",
                    message=last_error,
                    is_acknowledged=False,
                    created_at=utcnow(),
                )
                db.add(created_alert)
                db.flush()
            db.commit()
            if created_alert is not None:
                ws_manager.broadcast_threadsafe(
                    {
                        "type": "security_alert",
                        "alert": {
                            "id": created_alert.id,
                            "visitor_event_id": None,
                            "camera_id": cam.id,
                            "camera_name": cam.name,
                            "alert_type": created_alert.alert_type,
                            "severity": created_alert.severity,
                            "title": created_alert.title,
                            "message": created_alert.message,
                            "is_acknowledged": False,
                            "has_snapshot": False,
                            "created_at": created_alert.created_at.isoformat(),
                        },
                    }
                )
                create_notification(
                    db,
                    title=created_alert.title,
                    message=created_alert.message,
                    category="camera",
                    severity="warning",
                    alert_id=created_alert.id,
                )
            ws_manager.broadcast_threadsafe(
                {
                    "type": "camera_status",
                    "camera": {
                        "id": cam.id,
                        "name": cam.name,
                        "status": cam.status,
                        "is_active": cam.is_active,
                        "last_error": cam.last_error,
                    },
                }
            )
        except Exception as exc:
            logger.warning("Failed updating camera %d state: %s", self.camera_id, exc)
        finally:
            db.close()

    @staticmethod
    def _annotate_frame(frame_bgr: np.ndarray, detections: List[Dict]) -> np.ndarray:
        annotated = frame_bgr.copy()
        for det in detections:
            x1, y1, x2, y2 = det["bbox"]
            is_known = det["event_type"] == "recognized_resident"
            # OpenCV uses BGR: Emerald (129, 185, 16), Unknown Visitor -> Amber (45, 158, 245)
            box_color = (129, 185, 16) if is_known else (45, 158, 245)
            if det.get("liveness_status") == "spoof_suspected":
                box_color = (68, 68, 239)  # Red-orange warning

            cv2.rectangle(annotated, (x1, y1), (x2, y2), box_color, 2)
            label = det["person_label"]
            sim = det.get("similarity_score")
            if sim is not None and is_known:
                label = f"{label} ({sim:.2f})"
            liveness = det.get("liveness_status", "not_evaluated")
            if liveness in ("uncertain", "spoof_suspected"):
                label = f"{label} [{liveness}]"

            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
            y_top = max(0, y1 - th - 10)
            cv2.rectangle(annotated, (x1, y_top), (x1 + tw + 10, y_top + th + 10), box_color, -1)
            cv2.putText(
                annotated,
                label,
                (x1 + 5, y_top + th + 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (15, 23, 42),
                2,
                cv2.LINE_AA,
            )
        return annotated

    def _run_loop(self) -> None:
        settings = get_settings()
        db = SessionLocal()
        try:
            cam = db.query(Camera).filter(Camera.id == self.camera_id).first()
            if cam is None:
                return
            source_id = cam.source_identifier
            width = cam.resolution_width
            height = cam.resolution_height
            fps = cam.fps
        finally:
            db.close()

        cap = _open_video_capture(source_id, width, height, fps)
        if not cap.isOpened():
            err_msg = (
                f"Unable to open camera source '{source_id}'. "
                "Verify the webcam is connected, not locked by another app, and Windows camera privacy permissions allow access."
            )
            logger.error(err_msg)
            self._update_camera_db_state(
                status="error",
                is_active=False,
                last_error=err_msg,
                create_error_alert=True,
            )
            cap.release()
            return

        self._update_camera_db_state(status="connected", is_active=True, last_error=None)
        last_analysis_ts = 0.0
        consecutive_read_failures = 0

        try:
            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    consecutive_read_failures += 1
                    if consecutive_read_failures >= 15:
                        err_msg = f"Camera '{source_id}' stopped delivering frames."
                        self._update_camera_db_state(
                            status="error",
                            is_active=False,
                            last_error=err_msg,
                            create_error_alert=True,
                        )
                        break
                    time.sleep(0.05)
                    continue

                consecutive_read_failures = 0
                now = time.monotonic()

                if (now - last_analysis_ts) >= settings.CAMERA_ANALYSIS_INTERVAL_SEC:
                    last_analysis_ts = now
                    db_proc = SessionLocal()
                    try:
                        cam_row = db_proc.query(Camera).filter(Camera.id == self.camera_id).first()
                        if cam_row is not None:
                            cam_row.last_frame_at = utcnow()
                            db_proc.commit()
                        detections = event_processing_service.process_frame(
                            db=db_proc,
                            frame_bgr=frame,
                            camera=cam_row,
                            recent_kps=self._recent_kps,
                        )
                        self._latest_detections = detections
                    except Exception as exc:
                        logger.warning("Frame AI analysis error on camera %d: %s", self.camera_id, exc)
                    finally:
                        db_proc.close()

                annotated = self._annotate_frame(frame, self._latest_detections)
                ok_enc, jpeg_buf = cv2.imencode(
                    ".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 82]
                )
                if ok_enc:
                    with self._frame_lock:
                        self._latest_raw_bgr = frame
                        self._latest_jpeg = jpeg_buf.tobytes()

                time.sleep(max(0.02, 1.0 / max(1, fps)))
        finally:
            cap.release()
            if self._status != "error":
                self._update_camera_db_state(status="disconnected", is_active=False, last_error=None)


class CameraManager:
    """Registry of active camera workers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._workers: Dict[int, CameraStreamWorker] = {}

    def start_camera(self, camera_id: int) -> None:
        with self._lock:
            worker = self._workers.get(camera_id)
            if worker is None:
                worker = CameraStreamWorker(camera_id)
                self._workers[camera_id] = worker
            worker.start()

    def stop_camera(self, camera_id: int) -> None:
        with self._lock:
            worker = self._workers.pop(camera_id, None)
        if worker is not None:
            worker.stop()

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for w in workers:
            w.stop()

    def get_worker(self, camera_id: int) -> Optional[CameraStreamWorker]:
        with self._lock:
            return self._workers.get(camera_id)

    def mjpeg_generator(self, camera_id: int) -> Generator[bytes, None, None]:
        while True:
            worker = self.get_worker(camera_id)
            if worker is None:
                break
            jpeg = worker.get_latest_jpeg()
            if jpeg is not None:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                )
            time.sleep(0.06)


camera_manager = CameraManager()
