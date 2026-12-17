"""Init Platform V1 tables.

Revision ID: 20261217_0001
Revises:
"""

from collections.abc import Sequence

from alembic import op

from app.models import Base

revision: str = "20261217_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind)
