"""Persist student clarification and escalation consent conversations.

Revision ID: 0006_student_conversations
Revises: 0005_answer_confidence
Create Date: 2026-11-03
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_student_conversations"
down_revision: str | None = "0005_answer_confidence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "student_conversations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("original_question", sa.Text(), nullable=False),
        sa.Column("resolved_question", sa.Text(), nullable=True),
        sa.Column("transcript", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=40), nullable=False),
        sa.Column("clarification_turns", sa.Integer(), nullable=False),
        sa.Column("student_contact", sa.String(length=320), nullable=True),
        sa.Column("evidence_status", sa.String(length=20), nullable=True),
        sa.Column("escalation_reason", sa.String(length=30), nullable=True),
        sa.Column("retrieval_confidence", sa.Float(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "state IN ('awaiting_clarification', 'awaiting_escalation_consent', 'complete', 'declined')",
            name="ck_student_conversations_state",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_student_conversations_state_updated",
        "student_conversations",
        ["state", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_student_conversations_state_updated", table_name="student_conversations"
    )
    op.drop_table("student_conversations")
