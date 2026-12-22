"""Link Vera staff accounts to Clerk identities.

Revision ID: 0010_clerk_identity
Revises: 0009_document_freshness
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_clerk_identity"
down_revision: str | None = "0009_document_freshness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("admin_users", sa.Column("clerk_user_id", sa.String(length=255), nullable=True))
    op.create_unique_constraint(
        "uq_admin_users_clerk_user_id", "admin_users", ["clerk_user_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_admin_users_clerk_user_id", "admin_users", type_="unique")
    op.drop_column("admin_users", "clerk_user_id")
