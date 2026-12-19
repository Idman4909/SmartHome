import numpy as np
import pytest

from app.ai.face_recognition import face_recognition_service
from app.core.security import BiometricCipher
from app.database.session import SessionLocal
from app.models.entities import FaceEmbedding, Resident, SecurityAlert, VisitorEvent
from tests.test_api import req


def test_biometric_cipher_and_recognition_matching():
    cipher = BiometricCipher()
    vec = np.random.default_rng(42).normal(size=512).astype(np.float32)
    vec = vec / np.linalg.norm(vec)

    encrypted = cipher.encrypt_embedding(vec)
    assert encrypted != vec.tobytes()

    decrypted = cipher.decrypt_embedding(encrypted, dim=512)
    assert np.allclose(vec, decrypted, atol=1e-6)

    # Wrong key must fail decryption
    other_cipher = BiometricCipher(
        key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    )
    with pytest.raises(ValueError):
        other_cipher.decrypt_embedding(encrypted, dim=512)


def test_recognition_events_alerts_review_and_purge():
    login_res = req(
        "POST",
        "/api/auth/login",
        json={"username": "testadmin", "password": "StrongPassword123!"},
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Create a resident via API
    res_create = req(
        "POST",
        "/api/residents",
        headers=headers,
        json={
            "full_name": "Maya Chen",
            "relationship_label": "Family",
            "consent_given": True,
        },
    )
    assert res_create.status_code == 201
    resident_id = res_create.json()["id"]

    # Store an encrypted 512-d embedding directly in DB and reload matcher
    rng = np.random.default_rng(7)
    resident_vec = rng.normal(size=512).astype(np.float32)
    resident_vec /= np.linalg.norm(resident_vec)

    cipher = BiometricCipher()
    db = SessionLocal()
    try:
        db.add(
            FaceEmbedding(
                resident_id=resident_id,
                embedding_encrypted=cipher.encrypt_embedding(resident_vec),
                embedding_dim=512,
                model_name="buffalo_l",
                quality_score=0.92,
                source_type="upload",
            )
        )
        db.commit()
        loaded = face_recognition_service.reload_from_db(db)
        assert loaded >= 1

        # Similar vector should match Maya Chen
        close_vec = resident_vec + rng.normal(scale=0.02, size=512).astype(np.float32)
        match = face_recognition_service.match(close_vec, threshold=0.45)
        assert match.matched is True
        assert match.resident_id == resident_id
        assert match.resident_name == "Maya Chen"
        assert match.similarity_score is not None and match.similarity_score > 0.85

        # Orthogonal/random vector should classify as Unknown Visitor
        stranger_vec = rng.normal(size=512).astype(np.float32)
        stranger_match = face_recognition_service.match(stranger_vec, threshold=0.45)
        assert stranger_match.matched is False
        assert stranger_match.resident_id is None
        assert stranger_match.event_type == "unknown_visitor"

        # Insert an Unknown Visitor event + Security Alert to test history, review, alerts, and dashboard
        ev = VisitorEvent(
            resident_id=None,
            event_type="unknown_visitor",
            person_label="Unknown Visitor",
            similarity_score=stranger_match.similarity_score,
            liveness_status="passed",
            liveness_score=0.81,
            review_status="unreviewed",
        )
        db.add(ev)
        db.flush()
        al = SecurityAlert(
            visitor_event_id=ev.id,
            alert_type="unknown_visitor",
            severity="warning",
            title="Unknown Visitor Detected",
            message="Unknown visitor detected at entrance.",
            is_acknowledged=False,
        )
        db.add(al)
        db.commit()
        ev_id = ev.id
        al_id = al.id
    finally:
        db.close()

    # Filter history for unknown_visitor
    hist_res = req("GET", "/api/events?event_type=unknown_visitor", headers=headers)
    assert hist_res.status_code == 200
    assert hist_res.json()["total"] >= 1

    # Review & classify event
    rev_res = req(
        "PATCH",
        f"/api/events/{ev_id}/review",
        headers=headers,
        json={"review_status": "known_guest", "review_notes": "Delivery courier"},
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["review_status"] == "known_guest"

    # Acknowledge alert
    ack_res = req("POST", f"/api/alerts/{al_id}/acknowledge", headers=headers)
    assert ack_res.status_code == 200
    assert ack_res.json()["is_acknowledged"] is True

    # Dashboard reflects real event count
    dash_res = req("GET", "/api/dashboard/summary", headers=headers)
    assert dash_res.status_code == 200
    assert dash_res.json()["unknown_today"] >= 1

    # Cleanup
    assert req("DELETE", f"/api/events/{ev_id}", headers=headers).status_code == 200
    assert req("DELETE", f"/api/residents/{resident_id}", headers=headers).status_code == 200
