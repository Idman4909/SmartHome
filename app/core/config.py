from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


def _resolve_path(path_str: str) -> str:
    p = Path(path_str)
    if p.is_absolute():
        return str(p)
    return str((BASE_DIR / p).resolve())


def resolve_database_url(url: str) -> str:
    """Resolve relative SQLite paths against backend BASE_DIR so cwd never breaks DB lookup."""
    prefix = "sqlite:///"
    if not url.startswith(prefix):
        return url
    raw_path = url[len(prefix) :]
    if not raw_path or raw_path == ":memory:" or raw_path.startswith("file:"):
        return url
    # Keep already-absolute Windows (C:/...) or POSIX (/...) paths untouched
    p = Path(raw_path)
    if p.is_absolute():
        return url
    # Handle Windows relative paths like ./storage/smarthome_ai.db
    abs_path = (BASE_DIR / raw_path).resolve()
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{abs_path.as_posix()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "SmartHome AI"
    ENVIRONMENT: str = "development"
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Primary Database Connection (SQLite default for local setup; MySQL 8.0+ supported)
    DATABASE_URL: str = "sqlite:///./storage/smarthome_ai.db"

    JWT_SECRET_KEY: str = "CHANGE_THIS_IN_ENV_BEFORE_PRODUCTION"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    RESET_TOKEN_EXPIRE_MINUTES: int = 30
    BIOMETRIC_ENCRYPTION_KEY: str = ""

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    FRONTEND_BASE_URL: str = "http://localhost:5173"

    STORAGE_DIR: str = "./storage"
    SNAPSHOT_DIR: str = "./storage/snapshots"
    FACE_SAMPLES_DIR: str = "./storage/face_samples"

    # AI & Computer Vision
    INSIGHTFACE_MODEL_NAME: str = "buffalo_l"
    INSIGHTFACE_ROOT: str = "./storage/insightface_models"
    AI_EXECUTION_PROVIDER: str = "CPUExecutionProvider"
    MIN_FACE_SIZE_PX: int = 60
    MIN_BLUR_VARIANCE: float = 45.0
    CAMERA_ANALYSIS_INTERVAL_SEC: float = 0.5

    # AI Security Assistant (Real LLM providers: auto | openai | gemini | ollama | none)
    AI_PROVIDER: str = "auto"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.0-flash"
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "llama3.2"
    AI_ASSISTANT_TIMEOUT_SEC: float = 30.0

    # Optional SMTP Email Notifications & Password Reset delivery
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True

    @property
    def resolved_database_url(self) -> str:
        return resolve_database_url(self.DATABASE_URL)

    @property
    def resolved_storage_dir(self) -> str:
        return _resolve_path(self.STORAGE_DIR)

    @property
    def resolved_snapshot_dir(self) -> str:
        return _resolve_path(self.SNAPSHOT_DIR)

    @property
    def resolved_face_samples_dir(self) -> str:
        return _resolve_path(self.FACE_SAMPLES_DIR)

    @property
    def resolved_insightface_root(self) -> str:
        return _resolve_path(self.INSIGHTFACE_ROOT)

    @property
    def database_dialect(self) -> str:
        url = self.DATABASE_URL.lower()
        if url.startswith("mysql"):
            return "mysql"
        if url.startswith("sqlite"):
            return "sqlite"
        return url.split(":", 1)[0] if ":" in url else "unknown"

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def smtp_configured(self) -> bool:
        return bool(self.SMTP_HOST.strip() and self.SMTP_FROM_EMAIL.strip())

    def ensure_directories(self) -> None:
        for path_str in (
            self.resolved_storage_dir,
            self.resolved_snapshot_dir,
            self.resolved_face_samples_dir,
            self.resolved_insightface_root,
        ):
            Path(path_str).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    # Normalize resolved paths onto the instance attributes used across legacy code
    settings.STORAGE_DIR = settings.resolved_storage_dir
    settings.SNAPSHOT_DIR = settings.resolved_snapshot_dir
    settings.FACE_SAMPLES_DIR = settings.resolved_face_samples_dir
    settings.INSIGHTFACE_ROOT = settings.resolved_insightface_root
    settings.ensure_directories()
    return settings
