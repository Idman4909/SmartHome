"""Safe online backup utility for SmartHome AI SQLite database."""
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402


def main() -> int:
    settings = get_settings()
    if settings.database_dialect != "sqlite":
        print(f"Active database is '{settings.database_dialect}'.")
        print("For MySQL, create a consistent backup using mysqldump:")
        print("  mysqldump -u <user> -p --single-transaction --routines smarthome_ai > smarthome_ai_backup.sql")
        return 0

    raw_path = settings.resolved_database_url.replace("sqlite:///", "", 1)
    src = Path(raw_path)
    if not src.exists():
        print(f"[ERROR] SQLite database file not found: {src}")
        return 1

    backup_dir = Path(settings.resolved_storage_dir) / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dst = backup_dir / f"smarthome_ai_{stamp}.db"

    with sqlite3.connect(str(src)) as src_conn, sqlite3.connect(str(dst)) as dst_conn:
        src_conn.backup(dst_conn)

    print(f"[OK] Backup created successfully: {dst} ({dst.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
