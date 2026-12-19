import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import bcrypt
import jwt
import numpy as np
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(
    user_id: int,
    username: str,
    role: str,
    expires_minutes: Optional[int] = None,
) -> Tuple[str, str, datetime]:
    """Create a signed JWT access token along with its JTI and expiration timestamp."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    delta = timedelta(minutes=expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    expires_at = now + delta
    jti = str(uuid.uuid4())
    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, expires_at


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    return jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )


class BiometricCipher:
    """Encrypts and decrypts facial embedding vectors using Fernet (AES-128-CBC + HMAC-SHA256)."""

    def __init__(self, key: Optional[str] = None) -> None:
        settings = get_settings()
        raw_key = key or settings.BIOMETRIC_ENCRYPTION_KEY
        if not raw_key:
            if settings.ENVIRONMENT == "test":
                raw_key = Fernet.generate_key().decode("ascii")
            else:
                raise RuntimeError(
                    "BIOMETRIC_ENCRYPTION_KEY is not configured in .env. "
                    "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
                )
        self._fernet = Fernet(raw_key.encode("ascii") if isinstance(raw_key, str) else raw_key)

    def encrypt_embedding(self, embedding: np.ndarray) -> bytes:
        vec = np.asarray(embedding, dtype=np.float32).flatten()
        return self._fernet.encrypt(vec.tobytes())

    def decrypt_embedding(self, token: bytes, dim: int = 512) -> np.ndarray:
        try:
            raw_bytes = self._fernet.decrypt(token)
        except InvalidToken as exc:
            raise ValueError("Failed to decrypt biometric embedding: invalid key or corrupted payload") from exc
        vec = np.frombuffer(raw_bytes, dtype=np.float32).copy()
        if dim and vec.size != dim:
            raise ValueError(f"Unexpected embedding dimension {vec.size}, expected {dim}")
        return vec
