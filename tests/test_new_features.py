import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.ai.face_detection import FaceDetectionService
from app.core.config import get_settings
from app.database.init_db import ensure_default_settings
from app.database.session import SessionLocal
from app.models.entities import Camera, PasswordResetToken, User, VisitorEvent
from app.services.analysis_service import check_repeated_unknown_realtime
from tests.test_api import req


def _admin_headers() -> dict:
    res = req(
        "POST",
        "/api/auth/login",
        json={"username": "TESTADMIN", "password": "StrongPassword123!"},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_user_management_rbac_and_guards():
    admin_headers = _admin_headers()

    # Create a viewer user
    v_res = req(
        "POST",
        "/api/users",
        headers=admin_headers,
        json={
            "username": "familyviewer",
            "email": "viewer@example.com",
            "full_name": "Family Viewer",
            "password": "ViewerPassword123!",
            "role": "viewer",
            "is_active": True,
        },
    )
    assert v_res.status_code == 201, v_res.text
    viewer_id = v_res.json()["id"]

    # Viewer can log in
    v_login = req(
        "POST",
        "/api/auth/login",
        json={"username": "viewer@example.com", "password": "ViewerPassword123!"},
    )
    assert v_login.status_code == 200
    v_headers = {"Authorization": f"Bearer {v_login.json()['access_token']}"}

    # Viewer can read dashboard, events, alerts, notifications, assistant status, analysis summary
    assert req("GET", "/api/dashboard/summary", headers=v_headers).status_code == 200
    assert req("GET", "/api/events", headers=v_headers).status_code == 200
    assert req("GET", "/api/notifications", headers=v_headers).status_code == 200
    assert req("GET", "/api/assistant/status", headers=v_headers).status_code == 200
    assert req("GET", "/api/analysis/summary", headers=v_headers).status_code == 200

    # Viewer MUST be forbidden from admin endpoints
    assert req("GET", "/api/users", headers=v_headers).status_code == 403
    assert req("GET", "/api/residents", headers=v_headers).status_code == 403
    assert req("GET", "/api/audit-logs", headers=v_headers).status_code == 403
    assert req("POST", "/api/analysis/run", headers=v_headers).status_code == 403
    assert req("GET", "/api/events/export", headers=v_headers).status_code == 403

    # Last active admin cannot demote self
    me = req("GET", "/api/auth/me", headers=admin_headers).json()
    demote_res = req(
        "PUT",
        f"/api/users/{me['id']}",
        headers=admin_headers,
        json={"role": "viewer"},
    )
    assert demote_res.status_code == 400

    # Admin cannot delete self
    assert req("DELETE", f"/api/users/{me['id']}", headers=admin_headers).status_code == 400

    # Admin can reset viewer password and delete viewer
    rp = req(
        "POST",
        f"/api/users/{viewer_id}/reset-password",
        headers=admin_headers,
        json={"new_password": "NewViewerPassword456!"},
    )
    assert rp.status_code == 200
    assert (
        req(
            "POST",
            "/api/auth/login",
            json={"username": "familyviewer", "password": "NewViewerPassword456!"},
        ).status_code
        == 200
    )
    assert req("DELETE", f"/api/users/{viewer_id}", headers=admin_headers).status_code == 200


def test_forgot_and_reset_password_single_use():
    # Request reset without SMTP configured -> honest response, never leaks raw token
    fp = req("POST", "/api/auth/forgot-password", json={"email": "admin@example.com"})
    assert fp.status_code == 200
    body = fp.json()
    assert body["smtp_configured"] is False
    assert "token" not in body

    # Verify hashed token works once and rejects reuse
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "testadmin").first()
        assert user is not None
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=token_hash,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=15),
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        db.commit()
    finally:
        db.close()

    r1 = req(
        "POST",
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "RotatedPassword123!"},
    )
    assert r1.status_code == 200

    # Reuse must fail
    r2 = req(
        "POST",
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "AnotherPassword123!"},
    )
    assert r2.status_code == 400

    # Login with rotated password & restore original for subsequent tests
    l_new = req(
        "POST",
        "/api/auth/login",
        json={"username": "testadmin", "password": "RotatedPassword123!"},
    )
    assert l_new.status_code == 200
    h = {"Authorization": f"Bearer {l_new.json()['access_token']}"}
    cp = req(
        "POST",
        "/api/auth/change-password",
        headers=h,
        json={"current_password": "RotatedPassword123!", "new_password": "StrongPassword123!"},
    )
    assert cp.status_code == 200


def test_repeated_unknown_analysis_notifications_assistant_audit_and_csv():
    headers = _admin_headers()

    # Update alert rule threshold
    upd = req(
        "PUT",
        "/api/settings",
        headers=headers,
        json={
            "repeated_unknown_threshold": 3,
            "repeated_unknown_window_minutes": 15,
            "quiet_hours_enabled": True,
            "quiet_hours_start": "00:00",
            "quiet_hours_end": "23:59",
        },
    )
    assert upd.status_code == 200

    # Invalid HH:MM rejected
    bad_time = req("PUT", "/api/settings", headers=headers, json={"quiet_hours_start": "25:99"})
    assert bad_time.status_code == 400

    # Create camera & 3 recent unknown visitor events directly to exercise repeated-unknown rule
    db = SessionLocal()
    cam_id = None
    ev_ids = []
    try:
        cam = Camera(
            name="Side Gate Cam",
            source_identifier="0",
            location="Side Gate",
            status="disconnected",
        )
        db.add(cam)
        db.flush()
        cam_id = cam.id
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for i in range(3):
            ev = VisitorEvent(
                camera_id=cam.id,
                event_type="unknown_visitor",
                person_label="Unknown Visitor",
                similarity_score=0.18 + i * 0.01,
                liveness_status="passed",
                liveness_score=0.82,
                review_status="unreviewed",
                detected_at=now - timedelta(minutes=2 - i),
            )
            db.add(ev)
            db.flush()
            ev_ids.append(ev.id)
        db.commit()

        sys_settings = ensure_default_settings(db)
        alert = check_repeated_unknown_realtime(db, cam, sys_settings, latest_event_id=ev_ids[-1])
        assert alert is not None
        assert alert.alert_type == "repeated_unknown"
    finally:
        db.close()

    # Check alerts filter
    alerts_res = req("GET", "/api/alerts?alert_type=repeated_unknown", headers=headers)
    assert alerts_res.status_code == 200
    assert len(alerts_res.json()) >= 1

    # Check notifications inbox & mark all read
    notif_res = req("GET", "/api/notifications", headers=headers)
    assert notif_res.status_code == 200
    assert notif_res.json()["unread_count"] >= 1
    assert req("POST", "/api/notifications/read-all", headers=headers).status_code == 200
    assert req("GET", "/api/notifications", headers=headers).json()["unread_count"] == 0

    # Run AI Activity Analysis
    an_res = req("POST", "/api/analysis/run", headers=headers)
    assert an_res.status_code == 200
    summary = an_res.json()["summary"]
    assert summary["unknown_total"] >= 3
    assert len(summary["hourly_distribution"]) == 24

    # AI Security Assistant returns honest verified DB facts matching stored counts
    ask_res = req(
        "POST",
        "/api/assistant/ask",
        headers=headers,
        json={"question": "How many unknown visitors were detected today?"},
    )
    assert ask_res.status_code == 200
    ask = ask_res.json()
    assert ask["facts"]["events_today"]["unknown_visitors"] >= 3
    assert "Verified Database Facts" in ask["answer"] or ask["llm_available"] is True

    hist_res = req("GET", "/api/assistant/history", headers=headers)
    assert hist_res.status_code == 200
    assert len(hist_res.json()) >= 2
    assert req("DELETE", "/api/assistant/history", headers=headers).status_code == 200

    # Export CSV endpoint
    csv_res = req("GET", "/api/events/export", headers=headers)
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers.get("content-type", "")
    assert "unknown_visitor" in csv_res.text

    # Audit logs must exist and never leak password values
    aud_res = req("GET", "/api/audit-logs?limit=50", headers=headers)
    assert aud_res.status_code == 200
    assert aud_res.json()["total"] >= 1
    assert "StrongPassword123!" not in aud_res.text

    # System status endpoint
    sys_res = req("GET", "/api/system/status", headers=headers)
    assert sys_res.status_code == 200
    assert sys_res.json()["database"]["connected"] is True

    # Health endpoint
    h_res = req("GET", "/api/health")
    assert h_res.status_code == 200
    assert h_res.json()["database_connected"] is True

    # Clean up test camera & events
    for eid in ev_ids:
        req("DELETE", f"/api/events/{eid}", headers=headers)
    if cam_id:
        req("DELETE", f"/api/cameras/{cam_id}", headers=headers)


def test_corrupt_insightface_archive_detection(tmp_path: Path, monkeypatch):
    settings = get_settings()
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    bad_zip = models_dir / f"{settings.INSIGHTFACE_MODEL_NAME}.zip"
    bad_zip.write_bytes(b"PK\x03\x04truncated-corrupt-data")

    monkeypatch.setattr(settings, "INSIGHTFACE_ROOT", str(tmp_path))
    svc = FaceDetectionService()
    st = svc.get_status()
    assert st["archive_corrupted"] is True
    assert st["ready"] is False
    with pytest.raises(RuntimeError, match="incomplete or corrupted"):
        svc._ensure_loaded()
