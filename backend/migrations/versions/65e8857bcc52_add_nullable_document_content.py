"""add nullable document content

Revision ID: 65e8857bcc52
Revises: 331194f5b744
Create Date: 2026-09-28 14:21:57.109160

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '65e8857bcc52'
down_revision: Union[str, Sequence[str], None] = '331194f5b744'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('documents', sa.Column('content', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # Dropping this column permanently removes imported content.
    op.drop_column('documents', 'content')
