"""Add users.platform_role for Platform V1.

Revision ID: 20261217_0004
Revises: 20261027_0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261217_0004"
down_revision: str | None = "20261027_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "platform_role",
            sa.String(length=16),
            nullable=False,
            server_default="NONE",
        ),
    )
    op.execute("UPDATE users SET platform_role = 'ADMIN' WHERE is_platform_admin = 1")


def downgrade() -> None:
    op.drop_column("users", "platform_role")
