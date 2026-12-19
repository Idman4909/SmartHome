"""Initial baseline schema (users, residents, face_embeddings, cameras, events, alerts, settings)

Revision ID: 0001_initial_baseline
Revises:
Create Date: 2026-12-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _table_exists("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("username", sa.String(64), nullable=False, unique=True),
            sa.Column("email", sa.String(191), nullable=False, unique=True),
            sa.Column("full_name", sa.String(120), nullable=False),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("role", sa.Enum("admin", "viewer", name="user_role_enum"), nullable=False, server_default="admin"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("last_login_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )

    if not _table_exists("revoked_tokens"):
        op.create_table(
            "revoked_tokens",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("jti", sa.String(128), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"])

    if not _table_exists("residents"):
        op.create_table(
            "residents",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("full_name", sa.String(120), nullable=False),
            sa.Column("relationship_label", sa.String(64), nullable=False, server_default="Resident"),
            sa.Column("phone", sa.String(32), nullable=True),
            sa.Column("email", sa.String(191), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("consent_given", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("consent_timestamp", sa.DateTime(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_residents_full_name", "residents", ["full_name"])
        op.create_index("ix_residents_is_active", "residents", ["is_active"])

    if not _table_exists("face_embeddings"):
        op.create_table(
            "face_embeddings",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("resident_id", sa.Integer(), sa.ForeignKey("residents.id", ondelete="CASCADE"), nullable=False),
            sa.Column("embedding_encrypted", sa.LargeBinary(), nullable=False),
            sa.Column("embedding_dim", sa.Integer(), nullable=False, server_default=sa.text("512")),
            sa.Column("model_name", sa.String(64), nullable=False, server_default="buffalo_l"),
            sa.Column("quality_score", sa.Float(), nullable=False, server_default=sa.text("0")),
            sa.Column("sample_image_path", sa.String(512), nullable=True),
            sa.Column("source_type", sa.Enum("upload", "webcam", name="embedding_source_enum"), nullable=False, server_default="upload"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_face_embeddings_resident_id", "face_embeddings", ["resident_id"])

    if not _table_exists("cameras"):
        op.create_table(
            "cameras",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("source_identifier", sa.String(255), nullable=False, server_default="0"),
            sa.Column("location", sa.String(120), nullable=False, server_default="Main Entrance"),
            sa.Column("resolution_width", sa.Integer(), nullable=False, server_default=sa.text("640")),
            sa.Column("resolution_height", sa.Integer(), nullable=False, server_default=sa.text("480")),
            sa.Column("fps", sa.Integer(), nullable=False, server_default=sa.text("15")),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("status", sa.Enum("connected", "disconnected", "error", name="camera_status_enum"), nullable=False, server_default="disconnected"),
            sa.Column("last_error", sa.String(500), nullable=True),
            sa.Column("last_frame_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_cameras_is_enabled", "cameras", ["is_enabled"])
        op.create_index("ix_cameras_status", "cameras", ["status"])

    if not _table_exists("visitor_events"):
        op.create_table(
            "visitor_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True),
            sa.Column("resident_id", sa.Integer(), sa.ForeignKey("residents.id", ondelete="SET NULL"), nullable=True),
            sa.Column("event_type", sa.Enum("recognized_resident", "unknown_visitor", name="visitor_event_type_enum"), nullable=False),
            sa.Column("person_label", sa.String(120), nullable=False),
            sa.Column("similarity_score", sa.Float(), nullable=True),
            sa.Column("liveness_status", sa.Enum("passed", "uncertain", "spoof_suspected", "not_evaluated", name="liveness_status_enum"), nullable=False, server_default="not_evaluated"),
            sa.Column("liveness_score", sa.Float(), nullable=True),
            sa.Column("snapshot_path", sa.String(512), nullable=True),
            sa.Column("review_status", sa.Enum("unreviewed", "confirmed_resident", "known_guest", "benign_visitor", "suspicious", name="review_status_enum"), nullable=False, server_default="unreviewed"),
            sa.Column("review_notes", sa.Text(), nullable=True),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("detected_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_visitor_events_detected_at", "visitor_events", ["detected_at"])
        op.create_index("ix_visitor_events_camera_id", "visitor_events", ["camera_id"])
        op.create_index("ix_visitor_events_resident_id", "visitor_events", ["resident_id"])
        op.create_index("ix_visitor_events_review_status", "visitor_events", ["review_status"])
        op.create_index("idx_visitor_events_type_detected", "visitor_events", ["event_type", "detected_at"])

    if not _table_exists("security_alerts"):
        op.create_table(
            "security_alerts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("visitor_event_id", sa.Integer(), sa.ForeignKey("visitor_events.id", ondelete="CASCADE"), nullable=True),
            sa.Column("camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True),
            sa.Column("alert_type", sa.String(32), nullable=False),
            sa.Column("severity", sa.Enum("info", "warning", "attention", name="alert_severity_enum"), nullable=False, server_default="warning"),
            sa.Column("title", sa.String(180), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("is_acknowledged", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("acknowledged_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_security_alerts_alert_type", "security_alerts", ["alert_type"])
        op.create_index("idx_security_alerts_ack_created", "security_alerts", ["is_acknowledged", "created_at"])

    if not _table_exists("system_settings"):
        op.create_table(
            "system_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("recognition_threshold", sa.Float(), nullable=False, server_default=sa.text("0.45")),
            sa.Column("liveness_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("liveness_threshold", sa.Float(), nullable=False, server_default=sa.text("0.50")),
            sa.Column("store_unknown_snapshots", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("store_recognized_snapshots", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("retention_days", sa.Integer(), nullable=False, server_default=sa.text("30")),
            sa.Column("alert_cooldown_seconds", sa.Integer(), nullable=False, server_default=sa.text("15")),
            sa.Column("notifications_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("email_notifications_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("notification_email", sa.String(191), nullable=True),
            sa.Column("webhook_url", sa.String(512), nullable=True),
            sa.Column("privacy_consent_required", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )


def downgrade() -> None:
    # Deliberately conservative: baseline downgrade does not silently drop live user data.
    pass
