"""Store arXiv categories on items.

Revision ID: b7e1f3a2c4d5
Revises: 9c2d4e7a1b30
Create Date: 2026-12-05

The primary category comes first, then cross-lists, as arXiv lists them.
The filter and ranking step (milestone 2) uses these.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b7e1f3a2c4d5"
down_revision: Union[str, Sequence[str], None] = "9c2d4e7a1b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "items",
        sa.Column(
            "categories", postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"), nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("items", "categories")
