from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.database.session import Base, engine
from app.models.entities import RevokedToken, SystemSettings, VisitorEvent


_SYSTEM_SETTINGS_NEW_COLUMNS = [
    ("repeated_unknown_threshold", "INTEGER NOT NULL DEFAULT 3"),
    ("repeated_unknown_window_minutes", "INTEGER NOT NULL DEFAULT 15"),
    ("quiet_hours_enabled", "BOOLEAN NOT NULL DEFAULT 0"),
    ("quiet_hours_start", "VARCHAR(5) NOT NULL DEFAULT '23:00'"),
    ("quiet_hours_end", "VARCHAR(5) NOT NULL DEFAULT '06:00'"),
    ("activity_spike_multiplier", "FLOAT NOT NULL DEFAULT 2.5"),
]


def _ensure_additive_columns() -> None:
    """Safely add newly introduced nullable/defaulted columns without dropping existing data."""
    inspector = inspect(engine)
    if "system_settings" not in inspector.get_table_names():
        return
    existing_cols = {c["name"] for c in inspector.get_columns("system_settings")}
    dialect = engine.dialect.name
    with engine.begin() as conn:
        for col_name, col_def in _SYSTEM_SETTINGS_NEW_COLUMNS:
            if col_name in existing_cols:
                continue
            ddl = col_def
            if dialect == "mysql" and col_def.startswith("BOOLEAN"):
                ddl = col_def.replace("BOOLEAN", "TINYINT(1)")
            conn.execute(text(f"ALTER TABLE system_settings ADD COLUMN {col_name} {ddl}"))


def init_database() -> None:
    """Create missing tables and safely add new columns while preserving all existing rows."""
    import app.models.entities  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_additive_columns()


def ensure_default_settings(db: Session) -> SystemSettings:
    settings = db.query(SystemSettings).filter(SystemSettings.id == 1).first()
    if settings is None:
        settings = SystemSettings(id=1)
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


def cleanup_expired_tokens(db: Session) -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    deleted = db.query(RevokedToken).filter(RevokedToken.expires_at < now).delete()
    db.commit()
    return int(deleted or 0)


def purge_old_visitor_events(db: Session, retention_days: int) -> int:
    """Delete visitor events (and their snapshot files on disk) older than retention_days."""
    if retention_days <= 0:
        return 0

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=retention_days)
    old_events = (
        db.query(VisitorEvent)
        .filter(VisitorEvent.detected_at < cutoff)
        .all()
    )
    count = len(old_events)
    for ev in old_events:
        if ev.snapshot_path:
            try:
                p = Path(ev.snapshot_path)
                if p.exists() and p.is_file():
                    p.unlink()
            except OSError:
                pass
        db.delete(ev)
    if count:
        db.commit()
    return count
