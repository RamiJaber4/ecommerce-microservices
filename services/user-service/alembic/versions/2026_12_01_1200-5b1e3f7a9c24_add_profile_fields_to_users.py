"""add full_name and token_version to users

Revision ID: 5b1e3f7a9c24
Revises: c710f549bff0
Create Date: 2026-12-01 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5b1e3f7a9c24"
down_revision: str | Sequence[str] | None = "c710f549bff0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("full_name", sa.String(length=100), nullable=True))
    # The server default fills existing rows, so the NOT NULL column can be added in one step.
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "token_version")
    op.drop_column("users", "full_name")
