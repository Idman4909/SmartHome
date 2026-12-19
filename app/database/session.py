import re
from typing import Generator, Optional, Tuple

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine():
    settings = get_settings()
    url = settings.resolved_database_url
    connect_args = {}
    engine_kwargs = {
        "pool_pre_ping": True,
        "future": True,
    }
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    else:
        connect_args["connect_timeout"] = 5
        engine_kwargs["pool_recycle"] = 1800
        engine_kwargs["pool_size"] = 10
        engine_kwargs["max_overflow"] = 20

    eng = create_engine(url, connect_args=connect_args, **engine_kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return eng


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _sanitize_db_error(exc: Exception) -> str:
    msg = str(exc)
    # Strip credentials if any connection URI leaked into the exception text
    msg = re.sub(r"://([^:/@\s]+):([^@\s]+)@", r"://\1:***@", msg)
    if len(msg) > 260:
        msg = msg[:257] + "..."
    return msg


def get_database_status() -> Tuple[bool, str, Optional[str]]:
    dialect = get_settings().database_dialect
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, dialect, None
    except Exception as exc:
        return False, dialect, _sanitize_db_error(exc)


def check_database_health() -> bool:
    ok, _, _ = get_database_status()
    return ok
