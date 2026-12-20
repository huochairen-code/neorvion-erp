"""Platform V2: app-scoped sessions and platform grant fields.

Revision ID: 20261220_0005
Revises: 20261217_0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261220_0005"
down_revision: str | None = "20261217_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("platform_tenant_scope", sa.JSON(), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("platform_permissions", sa.JSON(), nullable=True),
    )
    op.add_column(
        "auth_sessions",
        sa.Column(
            "app_context",
            sa.String(length=16),
            nullable=False,
            server_default="erp",
        ),
    )


def downgrade() -> None:
    op.drop_column("auth_sessions", "app_context")
    op.drop_column("users", "platform_permissions")
    op.drop_column("users", "platform_tenant_scope")
