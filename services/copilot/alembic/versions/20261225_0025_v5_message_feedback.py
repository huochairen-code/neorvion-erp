"""V5：Copilot 用户反馈。同一用户对同一助手消息幂等更新。

Revision ID: 20261225_0025
Revises: 20261220_0024
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261225_0025"
down_revision: str | None = "20261220_0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "copilot_message_feedbacks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("rating", sa.String(length=8), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=True),
        sa.Column("comment", sa.Text(), server_default="", nullable=False),
        sa.Column("expected_answer", sa.Text(), server_default="", nullable=False),
        sa.Column("user_question", sa.Text(), server_default="", nullable=False),
        sa.Column("assistant_answer", sa.Text(), server_default="", nullable=False),
        sa.Column("request_id", sa.String(length=64), server_default="", nullable=False),
        sa.Column("business_task_id", sa.BigInteger(), nullable=True),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_message_feedbacks_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "message_id",
            name="uq_copilot_message_feedbacks_owner_message",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_message_feedbacks_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "conversation_id", "message_id"],
            [
                "copilot_messages.tenant_id",
                "copilot_messages.conversation_id",
                "copilot_messages.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_message_feedbacks_message",
        ),
        sa.CheckConstraint("rating IN ('UP','DOWN')", name="ck_copilot_message_feedback_rating"),
        sa.CheckConstraint(
            "reason IN ("
            "'INTENT_ERROR','ANSWER_ERROR','TOOL_SELECTION_ERROR','TOOL_EXECUTION_ERROR',"
            "'RETRIEVAL_INACCURATE','INCOMPLETE','HALLUCINATION','TOO_SLOW','OTHER'"
            ")",
            name="ck_copilot_message_feedback_reason",
        ),
    )
    op.create_index(
        "ix_copilot_message_feedbacks_updated",
        "copilot_message_feedbacks",
        ["tenant_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_message_feedbacks_updated", table_name="copilot_message_feedbacks")
    op.drop_table("copilot_message_feedbacks")
