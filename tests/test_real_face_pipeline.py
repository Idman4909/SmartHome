import base64
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.ai.face_detection import face_detection_service
from app.core.security import BiometricCipher
from app.database.session import SessionLocal
from app.models.entities import FaceEmbedding, SecurityAlert, VisitorEvent
from tests.test_api import req


def _sample_images_dir() -> Path:
    import insightface

    return Path(insightface.__file__).resolve().parent / "data" / "images"


def _crop_with_margin(img: np.ndarray, bbox: tuple[int, int, int, int], pad_ratio: float = 0.45) -> np.ndarray:
    h_img, w_img = img.shape[:2]
    x1, y1, x2, y2 = bbox
    bw, bh = x2 - x1, y2 - y1
    px = int(bw * pad_ratio)
    py = int(bh * pad_ratio)
    cx1 = max(0, x1 - px)
    cy1 = max(0, y1 - py)
    cx2 = min(w_img, x2 + px)
    cy2 = min(h_img, y2 + py)
    return img[cy1:cy2, cx1:cx2].copy()


def _encode_jpeg_bytes(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    return buf.tobytes()


def test_real_insightface_enrollment_and_recognition_pipeline():
    diag = face_detection_service.get_status()
    if not diag["model_files_present"]:
        pytest.skip("InsightFace model files not present locally; run scripts/download_models.py.")

    ready, model_name = face_detection_service.is_ready()
    assert ready is True
    assert model_name == "buffalo_l"

    img_dir = _sample_images_dir()
    group_img = cv2.imread(str(img_dir / "t1.jpg"))
    no_face_bytes = (img_dir / "mask_black.jpg").read_bytes()
    assert group_img is not None

    group_faces = face_detection_service.detect_faces(group_img)
    assert len(group_faces) >= 4

    # Crop face #0 (enrolled resident) and face #3 (distinct unknown visitor)
    enrolled_crop = _crop_with_margin(group_img, group_faces[0].bbox, pad_ratio=0.45)
    unknown_crop = _crop_with_margin(group_img, group_faces[3].bbox, pad_ratio=0.45)
    assert enrolled_crop.shape[0] >= 80 and enrolled_crop.shape[1] >= 80
    assert unknown_crop.shape[0] >= 80 and unknown_crop.shape[1] >= 80

    # Sign in as testadmin
    login_res = req(
        "POST",
        "/api/auth/login",
        json={"username": "testadmin", "password": "StrongPassword123!"},
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Create resident
    res_create = req(
        "POST",
        "/api/residents",
        headers=headers,
        json={
            "full_name": "Alice Johnson",
            "relationship_label": "Homeowner",
            "consent_given": True,
        },
    )
    assert res_create.status_code == 201
    resident_id = res_create.json()["id"]
    created_event_ids: list[int] = []

    try:
        # 1. Non-face image must be rejected cleanly and NOT saved
        bad_no_face = req(
            "POST",
            f"/api/residents/{resident_id}/faces/upload",
            headers=headers,
            files={"files": ("mask_black.jpg", no_face_bytes, "image/jpeg")},
        )
        assert bad_no_face.status_code == 400
        assert "No face detected" in bad_no_face.json()["detail"]

        # 2. Multi-face image must be rejected cleanly and NOT saved
        multi_face = req(
            "POST",
            f"/api/residents/{resident_id}/faces/upload",
            headers=headers,
            files={"files": ("group.jpg", _encode_jpeg_bytes(group_img), "image/jpeg")},
        )
        assert multi_face.status_code == 400
        assert "exactly one person" in multi_face.json()["detail"]

        # 3. Upload valid single-face photo -> must detect, encrypt, and save
        up_res = req(
            "POST",
            f"/api/residents/{resident_id}/faces/upload",
            headers=headers,
            files={"files": ("alice_upload.jpg", _encode_jpeg_bytes(enrolled_crop), "image/jpeg")},
        )
        assert up_res.status_code == 200, up_res.text
        up_data = up_res.json()
        assert len(up_data) == 1
        assert up_data[0]["resident_id"] == resident_id
        assert up_data[0]["source_type"] == "upload"
        assert up_data[0]["quality_score"] > 0.5

        # 4. Webcam capture endpoint (base64 JPEG) with slightly zoomed/shifted crop -> must detect, encrypt, and save
        webcam_crop = _crop_with_margin(group_img, group_faces[0].bbox, pad_ratio=0.55)
        b64_payload = "data:image/jpeg;base64," + base64.b64encode(_encode_jpeg_bytes(webcam_crop)).decode("ascii")
        cap_res = req(
            "POST",
            f"/api/residents/{resident_id}/faces/capture",
            headers=headers,
            json={"image_base64": b64_payload},
        )
        assert cap_res.status_code == 200, cap_res.text
        assert cap_res.json()["source_type"] == "webcam"

        # Verify encrypted embeddings in DB can be decrypted by BiometricCipher
        db = SessionLocal()
        try:
            emb_rows = db.query(FaceEmbedding).filter(FaceEmbedding.resident_id == resident_id).all()
            assert len(emb_rows) == 2
            cipher = BiometricCipher()
            for row in emb_rows:
                vec = cipher.decrypt_embedding(row.embedding_encrypted, dim=512)
                assert vec.shape == (512,)
                assert Path(row.sample_image_path).exists()
        finally:
            db.close()

        # 5. Analyze frame containing the enrolled resident -> must recognize Alice Johnson
        probe_resident_crop = _crop_with_margin(group_img, group_faces[0].bbox, pad_ratio=0.60)
        probe_b64 = "data:image/jpeg;base64," + base64.b64encode(_encode_jpeg_bytes(probe_resident_crop)).decode("ascii")
        rec_res = req(
            "POST",
            "/api/cameras/analyze-frame",
            headers=headers,
            json={"image_base64": probe_b64, "record_event": True},
        )
        assert rec_res.status_code == 200, rec_res.text
        rec_body = rec_res.json()
        assert rec_body["faces_detected"] == 1
        det_rec = rec_body["detections"][0]
        assert det_rec["event_type"] == "recognized_resident"
        assert det_rec["resident_id"] == resident_id
        assert det_rec["person_label"] == "Alice Johnson"
        assert det_rec["similarity_score"] is not None and det_rec["similarity_score"] >= 0.70
        assert det_rec["event_id"] is not None
        created_event_ids.append(det_rec["event_id"])

        # 6. Analyze frame containing an unenrolled person -> must classify as Unknown Visitor & create alert
        unk_b64 = "data:image/jpeg;base64," + base64.b64encode(_encode_jpeg_bytes(unknown_crop)).decode("ascii")
        unk_res = req(
            "POST",
            "/api/cameras/analyze-frame",
            headers=headers,
            json={"image_base64": unk_b64, "record_event": True},
        )
        assert unk_res.status_code == 200, unk_res.text
        unk_body = unk_res.json()
        assert unk_body["faces_detected"] == 1
        det_unk = unk_body["detections"][0]
        assert det_unk["event_type"] == "unknown_visitor"
        assert det_unk["resident_id"] is None
        assert det_unk["person_label"] == "Unknown Visitor"
        assert det_unk["event_id"] is not None
        assert det_unk["alert_id"] is not None
        created_event_ids.append(det_unk["event_id"])

        # Verify events & alerts exist in DB
        db = SessionLocal()
        try:
            ev_rec = db.query(VisitorEvent).filter(VisitorEvent.id == det_rec["event_id"]).first()
            ev_unk = db.query(VisitorEvent).filter(VisitorEvent.id == det_unk["event_id"]).first()
            al_unk = db.query(SecurityAlert).filter(SecurityAlert.id == det_unk["alert_id"]).first()
            assert ev_rec is not None and ev_rec.resident_id == resident_id
            assert ev_unk is not None and ev_unk.event_type == "unknown_visitor"
            assert al_unk is not None and al_unk.alert_type == "unknown_visitor"
        finally:
            db.close()

        # 7. Warmup endpoint works when admin calls it
        warm_res = req("POST", "/api/system/warmup-ai", headers=headers)
        assert warm_res.status_code == 200
        assert warm_res.json()["ready"] is True
    finally:
        for eid in created_event_ids:
            req("DELETE", f"/api/events/{eid}", headers=headers)
        req("DELETE", f"/api/residents/{resident_id}", headers=headers)
