import asyncio
import os
import tempfile

import httpx
import pytest
from cryptography.fernet import Fernet

# Configure isolated test environment before importing app
_tmp_dir = tempfile.mkdtemp(prefix="smarthome_test_")
os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_tmp_dir, 'test.db')}"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-automated-pytest-suite-only"
os.environ["BIOMETRIC_ENCRYPTION_KEY"] = Fernet.generate_key().decode("ascii")
os.environ["STORAGE_DIR"] = os.path.join(_tmp_dir, "storage")
os.environ["SNAPSHOT_DIR"] = os.path.join(_tmp_dir, "snapshots")
os.environ["FACE_SAMPLES_DIR"] = os.path.join(_tmp_dir, "face_samples")

from app.database.init_db import init_database  # noqa: E402
from app.main import app  # noqa: E402


async def _req(method: str, url: str, **kwargs) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        return await client.request(method, url, **kwargs)


def req(method: str, url: str, **kwargs) -> httpx.Response:
    return asyncio.run(_req(method, url, **kwargs))


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    init_database()


def test_setup_auth_and_logout_flow():
    # 1. Protected route must reject unauthenticated requests
    unauth = req("GET", "/api/dashboard/summary")
    assert unauth.status_code == 401

    # 2. Setup status initially has no admin
    status_res = req("GET", "/api/auth/setup-status")
    assert status_res.status_code == 200
    assert status_res.json()["has_admin"] is False
    assert status_res.json()["database_connected"] is True

    # 3. Register initial admin
    reg_res = req(
        "POST",
        "/api/auth/register-admin",
        json={
            "username": "testadmin",
            "email": "admin@example.com",
            "full_name": "Test Administrator",
            "password": "StrongPassword123!",
        },
    )
    assert reg_res.status_code == 201
    token = reg_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 4. Duplicate initial admin registration must be blocked
    dup_res = req(
        "POST",
        "/api/auth/register-admin",
        json={
            "username": "attacker",
            "email": "attacker@example.com",
            "full_name": "Attacker",
            "password": "StrongPassword123!",
        },
    )
    assert dup_res.status_code == 403

    # 5. Authenticated /me check
    me_res = req("GET", "/api/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["username"] == "testadmin"

    # 6. Logout must revoke token
    logout_res = req("POST", "/api/auth/logout", headers=headers)
    assert logout_res.status_code == 200

    revoked_res = req("GET", "/api/auth/me", headers=headers)
    assert revoked_res.status_code == 401

    # 7. Login with valid credentials works
    login_res = req(
        "POST",
        "/api/auth/login",
        json={"username": "testadmin", "password": "StrongPassword123!"},
    )
    assert login_res.status_code == 200


def test_residents_cameras_events_alerts_and_settings():
    login_res = req(
        "POST",
        "/api/auth/login",
        json={"username": "testadmin", "password": "StrongPassword123!"},
    )
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Consent required check
    no_consent = req(
        "POST",
        "/api/residents",
        headers=headers,
        json={"full_name": "No Consent", "consent_given": False},
    )
    assert no_consent.status_code == 400

    # Create resident
    res_create = req(
        "POST",
        "/api/residents",
        headers=headers,
        json={
            "full_name": "Jordan Lee",
            "relationship_label": "Owner",
            "email": "jordan@example.com",
            "consent_given": True,
        },
    )
    assert res_create.status_code == 201
    resident_id = res_create.json()["id"]

    # Update resident
    res_upd = req(
        "PUT",
        f"/api/residents/{resident_id}",
        headers=headers,
        json={"relationship_label": "Primary Homeowner"},
    )
    assert res_upd.status_code == 200
    assert res_upd.json()["relationship_label"] == "Primary Homeowner"

    # Invalid file upload rejected
    bad_upload = req(
        "POST",
        f"/api/residents/{resident_id}/faces/upload",
        headers=headers,
        files={"files": ("not_an_image.txt", b"hello world", "text/plain")},
    )
    assert bad_upload.status_code == 400

    # Create camera
    cam_res = req(
        "POST",
        "/api/cameras",
        headers=headers,
        json={
            "name": "Front Porch Cam",
            "source_identifier": "0",
            "location": "Front Door",
            "resolution_width": 640,
            "resolution_height": 480,
            "fps": 15,
        },
    )
    assert cam_res.status_code == 201
    cam_id = cam_res.json()["id"]

    # Update system settings
    set_res = req(
        "PUT",
        "/api/settings",
        headers=headers,
        json={"recognition_threshold": 0.48, "retention_days": 45},
    )
    assert set_res.status_code == 200
    assert set_res.json()["recognition_threshold"] == pytest.approx(0.48)
    assert set_res.json()["retention_days"] == 45

    # Dashboard summary reflects real DB counts
    dash_res = req("GET", "/api/dashboard/summary", headers=headers)
    assert dash_res.status_code == 200
    dash = dash_res.json()
    assert dash["total_residents"] == 1
    assert dash["cameras_total"] == 1
    assert len(dash["daily_analytics"]) == 7

    # Clean up camera and resident
    assert req("DELETE", f"/api/cameras/{cam_id}", headers=headers).status_code == 200
    assert req("DELETE", f"/api/residents/{resident_id}", headers=headers).status_code == 200
