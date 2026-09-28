"""Create the documents table.

Revision ID: 331194f5b744
Revises: None
Create Date: 2026-09-28
"""

from alembic import op
import sqlalchemy as sa

revision = "331194f5b744"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the first application table with database-generated defaults."""
    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Drop documents and permanently delete all rows in that table."""
    op.drop_table("documents")
