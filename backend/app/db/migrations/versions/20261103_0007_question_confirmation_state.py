"""Use question confirmation rather than escalation consent in student conversations.

Revision ID: 0007_question_confirmation_state
Revises: 0006_student_conversations
Create Date: 2026-11-03
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0007_question_confirmation_state"
down_revision: str | None = "0006_student_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_student_conversations_state", "student_conversations", type_="check"
    )
    op.create_check_constraint(
        "ck_student_conversations_state",
        "student_conversations",
        "state IN ('awaiting_clarification', 'awaiting_question_confirmation', 'complete')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_student_conversations_state", "student_conversations", type_="check"
    )
    op.create_check_constraint(
        "ck_student_conversations_state",
        "student_conversations",
        "state IN ('awaiting_clarification', 'awaiting_escalation_consent', 'complete', 'declined')",
    )
