"""Add document review dates and reminder tracking.

Revision ID: 0009_document_freshness
Revises: 0008_final_restatement
Create Date: 2026-11-07
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_document_freshness"
down_revision: str | None = "0008_final_restatement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("review_due_date", sa.Date(), nullable=True))
    op.add_column("documents", sa.Column("review_interval_days", sa.Integer(), nullable=True))
    op.add_column(
        "documents", sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "documents",
        sa.Column("last_reviewed_by", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "documents",
        sa.Column("review_reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_documents_last_reviewed_by_admin_users",
        "documents",
        "admin_users",
        ["last_reviewed_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_documents_review_interval_positive",
        "documents",
        "review_interval_days IS NULL OR review_interval_days > 0",
    )
    op.create_index(
        "ix_documents_status_review_due", "documents", ["status", "review_due_date"]
    )
    op.execute(
        """
        UPDATE documents AS d
        SET review_interval_days = CASE
                WHEN EXISTS (
                    SELECT 1 FROM questions_log AS q WHERE q.answer_document_id = d.id
                ) THEN 90
                ELSE 365
            END,
            review_due_date = GREATEST(
                COALESCE(d.approved_at, d.created_at)::date, d.effective_date
            )
                + CASE WHEN EXISTS (
                    SELECT 1 FROM questions_log AS q WHERE q.answer_document_id = d.id
                ) THEN 90 ELSE 365 END,
            last_reviewed_at = COALESCE(d.approved_at, d.created_at),
            last_reviewed_by = d.approved_by
        WHERE d.status = 'active'
        """
    )


def downgrade() -> None:
    op.drop_index("ix_documents_status_review_due", table_name="documents")
    op.drop_constraint("ck_documents_review_interval_positive", "documents", type_="check")
    op.drop_constraint(
        "fk_documents_last_reviewed_by_admin_users", "documents", type_="foreignkey"
    )
    op.drop_column("documents", "review_reminder_sent_at")
    op.drop_column("documents", "last_reviewed_by")
    op.drop_column("documents", "last_reviewed_at")
    op.drop_column("documents", "review_interval_days")
    op.drop_column("documents", "review_due_date")
