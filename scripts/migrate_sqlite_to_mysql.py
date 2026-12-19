"""
Safe, non-destructive SQLite -> MySQL migration utility for SmartHome AI.

Preserves:
- All table primary keys (IDs) and foreign key relationships
- Password hashes (bcrypt) without modification
- Encrypted biometric face embeddings (LONGBLOB verbatim; keep BIOMETRIC_ENCRYPTION_KEY unchanged!)
- All residents, cameras, visitor events, alerts, notifications, audit logs, insights, and settings

Usage:
  # Dry run (inspect source rows & verify target MySQL connection without writing)
  python scripts/migrate_sqlite_to_mysql.py --mysql-url "mysql+pymysql://smarthome_user:PASS@127.0.0.1:3306/smarthome_ai?charset=utf8mb4" --dry-run

  # Apply migration and verify row counts + sample checksums
  python scripts/migrate_sqlite_to_mysql.py --mysql-url "mysql+pymysql://smarthome_user:PASS@127.0.0.1:3306/smarthome_ai?charset=utf8mb4" --apply
"""
import argparse
import hashlib
import os
import sys
from pathlib import Path

from sqlalchemy import MetaData, create_engine, inspect, select, text

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.database.session import Base  # noqa: E402
import app.models.entities  # noqa: E402, F401

# Ordered strictly to satisfy foreign key constraints
MIGRATION_ORDER = [
    "users",
    "revoked_tokens",
    "password_reset_tokens",
    "residents",
    "face_embeddings",
    "cameras",
    "visitor_events",
    "security_alerts",
    "notifications",
    "audit_logs",
    "ai_activity_insights",
    "assistant_messages",
    "system_settings",
]


def _sha256_bytes(val) -> str:
    if val is None:
        return ""
    if isinstance(val, memoryview):
        val = val.tobytes()
    if isinstance(val, bytes):
        return hashlib.sha256(val).hexdigest()[:16]
    return hashlib.sha256(str(val).encode("utf-8")).hexdigest()[:16]


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely migrate SmartHome AI data from SQLite to MySQL.")
    parser.add_argument(
        "--sqlite-path",
        default=str(BACKEND_DIR / "storage" / "smarthome_ai.db"),
        help="Path to the source SQLite database file.",
    )
    parser.add_argument(
        "--mysql-url",
        default=os.environ.get("TARGET_MYSQL_URL", ""),
        help="Target MySQL SQLAlchemy URL (mysql+pymysql://user:pass@host:3306/smarthome_ai?charset=utf8mb4).",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Inspect and verify without writing to MySQL.")
    mode.add_argument("--apply", action="store_true", help="Copy data into MySQL and verify every table.")
    args = parser.parse_args()

    sqlite_file = Path(args.sqlite_path).resolve()
    if not sqlite_file.exists():
        print(f"[ERROR] Source SQLite database not found: {sqlite_file}")
        return 1

    if not args.mysql_url or not args.mysql_url.lower().startswith("mysql"):
        print("[ERROR] Please pass a valid --mysql-url starting with mysql+pymysql://")
        return 1

    sqlite_engine = create_engine(f"sqlite:///{sqlite_file.as_posix()}", future=True)
    mysql_engine = create_engine(args.mysql_url, pool_pre_ping=True, connect_args={"connect_timeout": 5}, future=True)

    src_insp = inspect(sqlite_engine)
    src_tables = set(src_insp.get_table_names())
    print(f"Source SQLite: {sqlite_file}")
    print(f"Source tables found: {sorted(src_tables)}")

    try:
        with mysql_engine.connect() as mconn:
            mconn.execute(text("SELECT 1"))
        print("[OK] Target MySQL connection verified.")
    except Exception as exc:
        print(f"[ERROR] Unable to connect to MySQL: {exc}")
        return 1

    # Reflect source schema & ensure target schema matches ORM models
    src_meta = MetaData()
    src_meta.reflect(bind=sqlite_engine)

    if args.dry_run:
        dst_insp = inspect(mysql_engine)
        dst_tables = set(dst_insp.get_table_names())
        print("\n=== DRY RUN SUMMARY ===")
        with sqlite_engine.connect() as sconn:
            for tbl in MIGRATION_ORDER:
                if tbl not in src_tables:
                    print(f"  {tbl:24s} source=N/A (not present yet)")
                    continue
                cnt = sconn.execute(text(f"SELECT COUNT(*) FROM `{tbl}`")).scalar() or 0
                dst_state = "exists" if tbl in dst_tables else "will be created"
                dst_cnt = "-"
                if tbl in dst_tables:
                    with mysql_engine.connect() as mconn:
                        dst_cnt = str(mconn.execute(text(f"SELECT COUNT(*) FROM `{tbl}`")).scalar() or 0)
                print(f"  {tbl:24s} source={cnt:<6d} mysql={dst_cnt:<6s} ({dst_state})")
        print("\nDry run complete. No data was modified.")
        return 0

    # Create target tables if missing (non-destructive)
    Base.metadata.create_all(bind=mysql_engine)

    # Guard against overwriting populated MySQL tables
    with mysql_engine.connect() as mconn:
        non_empty = []
        for tbl in MIGRATION_ORDER:
            if tbl == "system_settings":
                continue
            cnt = mconn.execute(text(f"SELECT COUNT(*) FROM `{tbl}`")).scalar() or 0
            if cnt > 0:
                non_empty.append((tbl, cnt))
        if non_empty:
            print("[ABORT] Target MySQL database already contains rows in:", non_empty)
            print("To protect existing MySQL data, migration aborted. Use an empty target database.")
            return 2

    print("\n=== COPYING DATA SQLITE -> MYSQL ===")
    all_verified = True
    with sqlite_engine.connect() as sconn, mysql_engine.begin() as mconn:
        mconn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        try:
            for tbl_name in MIGRATION_ORDER:
                if tbl_name not in src_tables:
                    continue
                src_tbl = src_meta.tables[tbl_name]
                dst_tbl = Base.metadata.tables[tbl_name]
                dst_cols = {c.name for c in dst_tbl.columns}

                rows = [dict(r._mapping) for r in sconn.execute(select(src_tbl)).all()]
                if tbl_name == "system_settings" and rows:
                    # Remove auto-inserted empty singleton row so source values are preserved verbatim
                    mconn.execute(text("DELETE FROM `system_settings` WHERE id = 1"))

                filtered_rows = [
                    {k: v for k, v in row.items() if k in dst_cols}
                    for row in rows
                ]
                if filtered_rows:
                    mconn.execute(dst_tbl.insert(), filtered_rows)

                # Reset AUTO_INCREMENT past max(id)
                if "id" in dst_cols and filtered_rows:
                    max_id = max(int(r["id"]) for r in filtered_rows if r.get("id") is not None)
                    mconn.execute(text(f"ALTER TABLE `{tbl_name}` AUTO_INCREMENT = {max_id + 1}"))

                dst_count = mconn.execute(text(f"SELECT COUNT(*) FROM `{tbl_name}`")).scalar() or 0
                ok = dst_count == len(rows)
                if not ok:
                    all_verified = False
                status_label = "OK" if ok else "MISMATCH"
                print(f"  [{status_label}] {tbl_name:24s} copied={len(rows)} mysql_count={dst_count}")

                # Extra integrity check for face_embeddings encrypted blobs & user password hashes
                if tbl_name == "users" and rows:
                    dst_users = {
                        r._mapping["id"]: _sha256_bytes(r._mapping["password_hash"])
                        for r in mconn.execute(text("SELECT id, password_hash FROM users")).all()
                    }
                    src_users = {r["id"]: _sha256_bytes(r["password_hash"]) for r in rows}
                    if src_users != dst_users:
                        print("  [ERROR] Password hash checksum mismatch on users table!")
                        all_verified = False
                if tbl_name == "face_embeddings" and rows:
                    dst_embs = {
                        r._mapping["id"]: _sha256_bytes(r._mapping["embedding_encrypted"])
                        for r in mconn.execute(text("SELECT id, embedding_encrypted FROM face_embeddings")).all()
                    }
                    src_embs = {r["id"]: _sha256_bytes(r["embedding_encrypted"]) for r in rows}
                    if src_embs != dst_embs:
                        print("  [ERROR] Biometric blob checksum mismatch on face_embeddings table!")
                        all_verified = False
        finally:
            mconn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

    if not all_verified:
        print("\n[FAILED] Verification detected mismatches. Do NOT switch backend/.env yet.")
        return 3

    print("\n[SUCCESS] All rows and integrity checksums verified!")
    print("Next step: Update DATABASE_URL in backend/.env to your MySQL URL (keep BIOMETRIC_ENCRYPTION_KEY unchanged!),")
    print("then restart the backend server. Keep your SQLite file as a backup until fully tested.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
