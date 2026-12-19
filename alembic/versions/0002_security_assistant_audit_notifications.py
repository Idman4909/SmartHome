"""Add password_reset_tokens, notifications, audit_logs, ai_activity_insights, assistant_messages, and alert rule columns

Revision ID: 0002_security_features
Revises: 0001_initial_baseline
Create Date: 2026-12-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_security_features"
down_revision: Union[str, None] = "0001_initial_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _column_exists(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(table):
        return False
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if not _table_exists("password_reset_tokens"):
        op.create_table(
            "password_reset_tokens",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("used_at", sa.DateTime(), nullable=True),
            sa.Column("created_ip", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])
        op.create_index("ix_password_reset_tokens_token_hash", "password_reset_tokens", ["token_hash"])
        op.create_index("ix_password_reset_tokens_expires_at", "password_reset_tokens", ["expires_at"])

    if not _table_exists("notifications"):
        op.create_table(
            "notifications",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
            sa.Column("alert_id", sa.Integer(), sa.ForeignKey("security_alerts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("title", sa.String(180), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("category", sa.String(32), nullable=False, server_default="alert"),
            sa.Column("severity", sa.String(24), nullable=False, server_default="warning"),
            sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("read_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
        op.create_index("ix_notifications_category", "notifications", ["category"])
        op.create_index("ix_notifications_is_read", "notifications", ["is_read"])
        op.create_index("ix_notifications_created_at", "notifications", ["created_at"])
        op.create_index("idx_notifications_user_read_created", "notifications", ["user_id", "is_read", "created_at"])

    if not _table_exists("audit_logs"):
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("username", sa.String(64), nullable=True),
            sa.Column("action", sa.String(80), nullable=False),
            sa.Column("resource_type", sa.String(64), nullable=False),
            sa.Column("resource_id", sa.String(64), nullable=True),
            sa.Column("status", sa.String(24), nullable=False, server_default="success"),
            sa.Column("ip_address", sa.String(64), nullable=True),
            sa.Column("user_agent", sa.String(255), nullable=True),
            sa.Column("details_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
        op.create_index("ix_audit_logs_username", "audit_logs", ["username"])
        op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
        op.create_index("ix_audit_logs_resource_type", "audit_logs", ["resource_type"])
        op.create_index("ix_audit_logs_status", "audit_logs", ["status"])
        op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
        op.create_index("idx_audit_logs_action_created", "audit_logs", ["action", "created_at"])

    if not _table_exists("ai_activity_insights"):
        op.create_table(
            "ai_activity_insights",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True),
            sa.Column("insight_type", sa.String(48), nullable=False),
            sa.Column("severity", sa.String(24), nullable=False, server_default="info"),
            sa.Column("title", sa.String(180), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False),
            sa.Column("evidence_json", sa.Text(), nullable=True),
            sa.Column("event_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("window_start", sa.DateTime(), nullable=True),
            sa.Column("window_end", sa.DateTime(), nullable=True),
            sa.Column("is_dismissed", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_ai_activity_insights_insight_type", "ai_activity_insights", ["insight_type"])
        op.create_index("ix_ai_activity_insights_created_at", "ai_activity_insights", ["created_at"])
        op.create_index("idx_ai_insights_dismissed_created", "ai_activity_insights", ["is_dismissed", "created_at"])

    if not _table_exists("assistant_messages"):
        op.create_table(
            "assistant_messages",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("role", sa.String(16), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("facts_json", sa.Text(), nullable=True),
            sa.Column("provider", sa.String(48), nullable=True),
            sa.Column("model_name", sa.String(120), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_assistant_messages_user_id", "assistant_messages", ["user_id"])
        op.create_index("idx_assistant_messages_user_created", "assistant_messages", ["user_id", "created_at"])

    # Safely add new alert-rule columns to system_settings while preserving existing row values
    new_cols = [
        ("repeated_unknown_threshold", sa.Column("repeated_unknown_threshold", sa.Integer(), nullable=False, server_default=sa.text("3"))),
        ("repeated_unknown_window_minutes", sa.Column("repeated_unknown_window_minutes", sa.Integer(), nullable=False, server_default=sa.text("15"))),
        ("quiet_hours_enabled", sa.Column("quiet_hours_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0"))),
        ("quiet_hours_start", sa.Column("quiet_hours_start", sa.String(5), nullable=False, server_default="23:00")),
        ("quiet_hours_end", sa.Column("quiet_hours_end", sa.String(5), nullable=False, server_default="06:00")),
        ("activity_spike_multiplier", sa.Column("activity_spike_multiplier", sa.Float(), nullable=False, server_default=sa.text("2.5"))),
    ]
    missing = [col for name, col in new_cols if not _column_exists("system_settings", name)]
    if missing:
        with op.batch_alter_table("system_settings") as batch_op:
            for col in missing:
                batch_op.add_column(col)


def downgrade() -> None:
    if _table_exists("assistant_messages"):
        op.drop_table("assistant_messages")
    if _table_exists("ai_activity_insights"):
        op.drop_table("ai_activity_insights")
    if _table_exists("audit_logs"):
        op.drop_table("audit_logs")
    if _table_exists("notifications"):
        op.drop_table("notifications")
    if _table_exists("password_reset_tokens"):
        op.drop_table("password_reset_tokens")
    with op.batch_alter_table("system_settings") as batch_op:
        for col_name in (
            "activity_spike_multiplier",
            "quiet_hours_end",
            "quiet_hours_start",
            "quiet_hours_enabled",
            "repeated_unknown_window_minutes",
            "repeated_unknown_threshold",
        ):
            if _column_exists("system_settings", col_name):
                batch_op.drop_column(col_name)
