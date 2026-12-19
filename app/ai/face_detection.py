import base64
import io
import logging
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class DetectedFace:
    bbox: Tuple[int, int, int, int]
    det_score: float
    embedding: np.ndarray
    kps: Optional[np.ndarray]
    quality_ok: bool
    quality_score: float
    quality_reason: str
    liveness_status: str
    liveness_score: float


class FaceDetectionService:
    """Real computer vision face detector & ArcFace embedder powered by InsightFace + OpenCV."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._app = None
        self._load_error: Optional[str] = None

    def _inspect_model_files(self) -> Dict[str, Any]:
        settings = get_settings()
        model_name = settings.INSIGHTFACE_MODEL_NAME
        models_dir = Path(settings.resolved_insightface_root) / "models"
        extracted_dir = models_dir / model_name
        zip_path = models_dir / f"{model_name}.zip"

        onnx_files = (
            [p.name for p in extracted_dir.glob("*.onnx") if p.stat().st_size >= 100 * 1024]
            if extracted_dir.exists() and extracted_dir.is_dir()
            else []
        )
        zip_exists = zip_path.exists()
        zip_size = zip_path.stat().st_size if zip_exists else 0
        zip_valid = False
        if zip_exists and zip_size > 0:
            try:
                zip_valid = zipfile.is_zipfile(zip_path)
            except OSError:
                zip_valid = False

        # Buffalo packs require at least detection + recognition ONNX models (>= 2 valid ONNX files)
        valid_extracted = len(onnx_files) >= 2
        archive_corrupted = bool(zip_exists and not zip_valid and not valid_extracted)
        return {
            "model_name": model_name,
            "models_dir": str(models_dir),
            "extracted_exists": extracted_dir.exists(),
            "onnx_files_count": len(onnx_files),
            "onnx_files": sorted(onnx_files),
            "valid_extracted": valid_extracted,
            "zip_exists": zip_exists,
            "zip_size_bytes": zip_size,
            "zip_valid": zip_valid,
            "archive_corrupted": archive_corrupted,
        }

    def get_status(self) -> Dict[str, Any]:
        """Non-blocking diagnostic status of the InsightFace engine and local model pack."""
        info = self._inspect_model_files()
        loaded = self._app is not None
        providers: List[str] = []
        try:
            import onnxruntime as ort
            providers = list(ort.get_available_providers())
        except Exception:
            providers = []

        if loaded:
            message = f"InsightFace model '{info['model_name']}' is loaded and ready."
        elif info["archive_corrupted"]:
            size_mb = info["zip_size_bytes"] / (1024 * 1024)
            message = (
                f"Model archive '{info['model_name']}.zip' is incomplete or corrupted ({size_mb:.1f} MB). "
                f"Run 'python scripts/download_models.py' in backend/ to download a valid model pack."
            )
        elif info["valid_extracted"]:
            message = (
                f"Model files verified ({info['onnx_files_count']} ONNX files). "
                "Engine will load automatically on first enrollment or camera frame analysis."
            )
        elif self._load_error:
            message = f"Engine load error: {self._load_error}"
        else:
            message = (
                f"Model pack '{info['model_name']}' is not downloaded yet. "
                "Run 'python scripts/download_models.py' or trigger first face analysis with internet access."
            )

        return {
            "ready": loaded,
            "model_files_present": info["valid_extracted"],
            "archive_corrupted": info["archive_corrupted"],
            "archive_size_bytes": info["zip_size_bytes"],
            "model_name": info["model_name"],
            "models_dir": info["models_dir"],
            "onnx_files_count": info["onnx_files_count"],
            "onnx_providers": providers,
            "error": self._load_error,
            "message": message,
        }

    def _ensure_loaded(self) -> None:
        if self._app is not None:
            return
        with self._lock:
            if self._app is not None:
                return
            info = self._inspect_model_files()
            if info["archive_corrupted"]:
                size_mb = info["zip_size_bytes"] / (1024 * 1024)
                msg = (
                    f"InsightFace model archive '{info['model_name']}.zip' is incomplete or corrupted "
                    f"({size_mb:.1f} MB). Delete it and run 'python scripts/download_models.py' inside "
                    "backend/ to re-download the valid model pack before enrolling or recognizing faces."
                )
                self._load_error = msg
                raise RuntimeError(msg)

            settings = get_settings()
            try:
                from insightface.app import FaceAnalysis

                face_app = FaceAnalysis(
                    name=settings.INSIGHTFACE_MODEL_NAME,
                    root=settings.resolved_insightface_root,
                    providers=[settings.AI_EXECUTION_PROVIDER],
                )
                face_app.prepare(ctx_id=-1, det_size=(640, 640))
                self._app = face_app
                self._load_error = None
                logger.info(
                    "InsightFace FaceAnalysis loaded successfully (model=%s)",
                    settings.INSIGHTFACE_MODEL_NAME,
                )
            except Exception as exc:
                self._load_error = str(exc)
                logger.exception("Failed to initialize InsightFace model: %s", exc)
                raise RuntimeError(f"AI face recognition engine failed to initialize: {exc}") from exc

    def is_ready(self) -> Tuple[bool, str]:
        if self._app is not None:
            return True, get_settings().INSIGHTFACE_MODEL_NAME
        try:
            self._ensure_loaded()
            return True, get_settings().INSIGHTFACE_MODEL_NAME
        except Exception as exc:
            return False, f"unavailable: {exc}"

    @staticmethod
    def decode_image_bytes(image_bytes: bytes, max_bytes: int = 10 * 1024 * 1024) -> np.ndarray:
        if not image_bytes:
            raise ValueError("Uploaded image is empty.")
        if len(image_bytes) > max_bytes:
            raise ValueError("Image exceeds maximum allowed size of 10 MB.")
        frame = None
        # Normalize EXIF orientation (e.g. rotated smartphone portrait photos) safely via Pillow first
        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                transposed = ImageOps.exif_transpose(img)
                rgb = transposed.convert("RGB")
                frame = cv2.cvtColor(np.asarray(rgb, dtype=np.uint8), cv2.COLOR_RGB2BGR)
        except Exception:
            arr = np.frombuffer(image_bytes, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)

        if frame is None or frame.size == 0:
            raise ValueError("Invalid or unsupported image file. Please upload a valid JPEG/PNG/WEBP image.")
        h, w = frame.shape[:2]
        if w < 80 or h < 80:
            raise ValueError("Image resolution is too small (minimum 80x80 pixels).")
        return frame

    @classmethod
    def decode_base64_image(cls, b64_str: str) -> np.ndarray:
        cleaned = b64_str.strip()
        if "," in cleaned and cleaned.startswith("data:image"):
            cleaned = cleaned.split(",", 1)[1]
        try:
            raw = base64.b64decode(cleaned, validate=True)
        except Exception as exc:
            raise ValueError("Malformed base64 image payload.") from exc
        return cls.decode_image_bytes(raw)

    @staticmethod
    def evaluate_face_quality(
        frame_bgr: np.ndarray,
        bbox: Tuple[int, int, int, int],
        det_score: float,
    ) -> Tuple[bool, float, str]:
        settings = get_settings()
        h_img, w_img = frame_bgr.shape[:2]
        x1, y1, x2, y2 = bbox
        x1_c, y1_c = max(0, x1), max(0, y1)
        x2_c, y2_c = min(w_img, x2), min(h_img, y2)
        fw = x2_c - x1_c
        fh = y2_c - y1_c

        if fw < settings.MIN_FACE_SIZE_PX or fh < settings.MIN_FACE_SIZE_PX:
            return (
                False,
                0.2,
                f"Detected face is too small ({fw}x{fh}px; minimum {settings.MIN_FACE_SIZE_PX}px). Move closer to the camera.",
            )

        if det_score < 0.55:
            return (
                False,
                round(float(det_score), 3),
                f"Face detection confidence too low ({det_score:.2f}). Ensure clear frontal lighting.",
            )

        roi = frame_bgr[y1_c:y2_c, x1_c:x2_c]
        if roi.size == 0:
            return False, 0.0, "Invalid face region."

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        mean_brightness = float(np.mean(gray))

        if blur_var < settings.MIN_BLUR_VARIANCE:
            return (
                False,
                round(min(0.49, blur_var / max(settings.MIN_BLUR_VARIANCE, 1.0) * 0.5), 3),
                f"Image is too blurry (sharpness={blur_var:.1f}, min={settings.MIN_BLUR_VARIANCE:.1f}).",
            )

        if mean_brightness < 25.0 or mean_brightness > 235.0:
            return (
                False,
                0.35,
                "Lighting is too dark or overexposed for reliable facial enrollment.",
            )

        sharp_norm = min(1.0, blur_var / 250.0)
        quality_score = round(float(0.6 * min(1.0, det_score) + 0.4 * sharp_norm), 3)
        return True, quality_score, "OK"

    @staticmethod
    def evaluate_liveness(
        frame_bgr: np.ndarray,
        bbox: Tuple[int, int, int, int],
        kps: Optional[np.ndarray] = None,
        recent_kps: Optional[Deque[np.ndarray]] = None,
    ) -> Tuple[str, float]:
        """
        Basic passive + temporal liveness heuristic.
        Note: Software-only RGB anti-spoofing cannot guarantee 100% protection against high-resolution replay attacks.
        """
        h_img, w_img = frame_bgr.shape[:2]
        x1, y1, x2, y2 = bbox
        x1_c, y1_c = max(0, x1), max(0, y1)
        x2_c, y2_c = min(w_img, x2), min(h_img, y2)
        roi = frame_bgr[y1_c:y2_c, x1_c:x2_c]
        if roi.size == 0 or roi.shape[0] < 32 or roi.shape[1] < 32:
            return "not_evaluated", 0.0

        ycrcb = cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb)
        cr_std = float(np.std(ycrcb[:, :, 1]))
        cb_std = float(np.std(ycrcb[:, :, 2]))
        chroma_score = min(1.0, (cr_std + cb_std) / 22.0)

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        resized = cv2.resize(gray, (96, 96))
        lap_var = float(cv2.Laplacian(resized, cv2.CV_64F).var())
        texture_score = min(1.0, lap_var / 180.0)

        f_transform = np.fft.fft2(resized.astype(np.float32))
        f_shift = np.fft.fftshift(f_transform)
        mag = np.abs(f_shift)
        cy, cx = 48, 48
        y_grid, x_grid = np.ogrid[:96, :96]
        dist = np.sqrt((x_grid - cx) ** 2 + (y_grid - cy) ** 2)
        total_energy = float(np.sum(mag) + 1e-6)
        high_freq_energy = float(np.sum(mag[dist > 28]))
        hf_ratio = high_freq_energy / total_energy
        freq_score = 1.0 - min(1.0, abs(hf_ratio - 0.32) * 2.2)

        motion_score = 0.7
        if kps is not None and recent_kps is not None and len(recent_kps) >= 4:
            stacked = np.stack(list(recent_kps), axis=0)
            face_w = max(1.0, float(x2_c - x1_c))
            disp = np.mean(np.std(stacked, axis=0)) / face_w
            if disp < 0.0008:
                motion_score = 0.15
            elif disp < 0.08:
                motion_score = 0.95
            else:
                motion_score = 0.65

        combined = float(
            0.30 * chroma_score
            + 0.25 * texture_score
            + 0.20 * freq_score
            + 0.25 * motion_score
        )
        combined = round(max(0.0, min(1.0, combined)), 3)

        if combined >= 0.50:
            return "passed", combined
        if combined >= 0.34:
            return "uncertain", combined
        return "spoof_suspected", combined

    def detect_faces(
        self,
        frame_bgr: np.ndarray,
        recent_kps: Optional[Deque[np.ndarray]] = None,
    ) -> List[DetectedFace]:
        self._ensure_loaded()
        faces = self._app.get(frame_bgr)
        results: List[DetectedFace] = []
        for face in faces:
            bbox_arr = np.asarray(face.bbox, dtype=int).tolist()
            bbox = (bbox_arr[0], bbox_arr[1], bbox_arr[2], bbox_arr[3])
            det_score = float(getattr(face, "det_score", 0.0))
            emb = getattr(face, "normed_embedding", None)
            if emb is None:
                raw_emb = getattr(face, "embedding", None)
                if raw_emb is None:
                    continue
                norm = float(np.linalg.norm(raw_emb))
                emb = raw_emb / norm if norm > 0 else raw_emb
            emb = np.asarray(emb, dtype=np.float32).flatten()

            kps = getattr(face, "kps", None)
            quality_ok, quality_score, quality_reason = self.evaluate_face_quality(
                frame_bgr, bbox, det_score
            )
            liveness_status, liveness_score = self.evaluate_liveness(
                frame_bgr, bbox, kps=kps, recent_kps=recent_kps
            )
            results.append(
                DetectedFace(
                    bbox=bbox,
                    det_score=det_score,
                    embedding=emb,
                    kps=kps,
                    quality_ok=quality_ok,
                    quality_score=quality_score,
                    quality_reason=quality_reason,
                    liveness_status=liveness_status,
                    liveness_score=liveness_score,
                )
            )
        return results

    def extract_enrollment_face(self, frame_bgr: np.ndarray) -> DetectedFace:
        """Detect and validate a single high-quality face for resident enrollment."""
        detected = self.detect_faces(frame_bgr)
        if not detected:
            raise ValueError(
                "No face detected in the provided image. Please upload a clear, front-facing photograph."
            )
        if len(detected) > 1:
            raise ValueError(
                f"Detected {len(detected)} faces in the image. Enrollment requires exactly one person in frame."
            )
        face = detected[0]
        if not face.quality_ok:
            raise ValueError(face.quality_reason)
        return face


face_detection_service = FaceDetectionService()
