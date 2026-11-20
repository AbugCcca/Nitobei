"""Add the daily collection pipeline tables and seed topics/sources.

Revision ID: 9c2d4e7a1b30
Revises: 65e8857bcc52
Create Date: 2026-11-20

Eight tables for milestone 1 (HANDOFF.md section 8). `deliveries` belongs to
Hive and is intentionally not created here. Vector columns wait until the
embedding model is chosen (milestone 2).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "9c2d4e7a1b30"
down_revision: Union[str, Sequence[str], None] = "65e8857bcc52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TEXT_ARRAY = postgresql.ARRAY(sa.Text())


def created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def updated_at() -> sa.Column:
    return sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "topics",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=True),
        sa.Column("arxiv_categories", TEXT_ARRAY, server_default=sa.text("'{}'"), nullable=False),
        sa.Column("keywords", TEXT_ARRAY, server_default=sa.text("'{}'"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        created_at(),
        updated_at(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", name="uq_topics_slug"),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_topics_weekday_iso"),
    )
    # One active topic per ISO weekday (1 = Monday); disabled topics may share a day.
    op.create_index(
        "uq_topics_enabled_weekday", "topics", ["weekday"], unique=True,
        postgresql_where=sa.text("enabled AND weekday IS NOT NULL"),
    )

    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("last_fetched_at", sa.DateTime(timezone=True), nullable=True),
        created_at(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "url", name="uq_sources_kind_url"),
        sa.CheckConstraint("kind IN ('arxiv', 'hf_daily', 'rss')", name="ck_sources_kind"),
    )

    op.create_table(
        "items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("canonical_key", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("arxiv_id", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("authors", TEXT_ARRAY, server_default=sa.text("'{}'"), nullable=False),
        sa.Column("abstract", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("pdf_url", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pdf_path", sa.Text(), nullable=True),
        sa.Column("content_sha256", sa.Text(), nullable=True),
        created_at(),
        updated_at(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_key", name="uq_items_canonical_key"),
        sa.UniqueConstraint("arxiv_id", name="uq_items_arxiv_id"),
        sa.CheckConstraint("kind IN ('paper', 'article')", name="ck_items_kind"),
        # Stored without the version suffix: 2611.01234v2 -> 2611.01234.
        sa.CheckConstraint("arxiv_id !~ 'v[0-9]+$'", name="ck_items_arxiv_id_unversioned"),
        sa.CheckConstraint("content_sha256 ~ '^[0-9a-f]{64}$'", name="ck_items_content_sha256_hex"),
    )

    op.create_table(
        "item_sightings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("seen_on", sa.Date(), nullable=False),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("popularity", sa.Integer(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="RESTRICT"),
        # Re-running the same day records nothing new.
        sa.UniqueConstraint("item_id", "source_id", "seen_on", name="uq_item_sightings_daily"),
        sa.CheckConstraint("popularity >= 0", name="ck_item_sightings_popularity"),
    )
    op.create_index("ix_item_sightings_seen_on", "item_sightings", ["seen_on"])
    op.create_index("ix_item_sightings_source_id", "item_sightings", ["source_id"])

    op.create_table(
        "digests",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("digest_date", sa.Date(), nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        created_at(),
        updated_at(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("kind", "digest_date", name="uq_digests_kind_date"),
        sa.CheckConstraint("kind IN ('daily', 'weekly')", name="ck_digests_kind"),
        sa.CheckConstraint("status IN ('draft', 'ready', 'failed')", name="ck_digests_status"),
        sa.CheckConstraint("(status = 'ready') = (ready_at IS NOT NULL)", name="ck_digests_ready_at"),
    )
    op.create_index("ix_digests_topic_id", "digests", ["topic_id"])

    op.create_table(
        "digest_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("digest_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("rank", sa.SmallInteger(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        # Item references the summary cites; the server validates them before saving.
        sa.Column("citations", postgresql.JSONB(), server_default=sa.text("'[]'"), nullable=False),
        created_at(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["digest_id"], ["digests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("digest_id", "rank", name="uq_digest_entries_rank"),
        sa.UniqueConstraint("digest_id", "item_id", name="uq_digest_entries_item"),
        sa.CheckConstraint("rank >= 1", name="ck_digest_entries_rank"),
        sa.CheckConstraint("jsonb_typeof(citations) = 'array'", name="ck_digest_entries_citations"),
    )
    op.create_index("ix_digest_entries_item_id", "digest_entries", ["item_id"])

    op.create_table(
        "job_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("job", sa.Text(), nullable=False),
        sa.Column("run_date", sa.Date(), nullable=False),
        sa.Column("step", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempt", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("detail", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'skipped')", name="ck_job_runs_status"
        ),
        sa.CheckConstraint("attempt >= 1", name="ck_job_runs_attempt"),
        sa.CheckConstraint(
            "(status = 'running') = (finished_at IS NULL)", name="ck_job_runs_finished_at"
        ),
        sa.CheckConstraint("finished_at >= started_at", name="ck_job_runs_time_order"),
    )
    op.create_index("ix_job_runs_job_date_step", "job_runs", ["job", "run_date", "step"])
    # A step of a given day's job cannot run twice at the same time.
    op.create_index(
        "uq_job_runs_one_running", "job_runs", ["job", "run_date", "step"], unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        # e.g. "digest.ready:daily:2026-11-20"; a re-run cannot emit the event twice.
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        created_at(),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key", name="uq_outbox_events_dedupe_key"),
        sa.CheckConstraint("jsonb_typeof(payload) = 'object'", name="ck_outbox_events_payload"),
    )
    # Hive reads unpublished events oldest first.
    op.create_index(
        "ix_outbox_events_unpublished", "outbox_events", ["created_at"],
        postgresql_where=sa.text("published_at IS NULL"),
    )

    seed()


def seed() -> None:
    """Starting data from HANDOFF.md section 6; editable later from the web UI."""
    topics = sa.table(
        "topics",
        sa.column("slug", sa.Text()),
        sa.column("name", sa.Text()),
        sa.column("weekday", sa.SmallInteger()),
        sa.column("arxiv_categories", TEXT_ARRAY),
        sa.column("keywords", TEXT_ARRAY),
    )
    op.bulk_insert(topics, [
        {
            "slug": "llm", "name": "LLM", "weekday": 1,
            "arxiv_categories": ["cs.CL", "cs.LG", "cs.AI"],
            "keywords": ["large language model", "LLM", "reasoning", "post-training", "agent"],
        },
        {
            "slug": "world-models", "name": "世界模型", "weekday": 2,
            "arxiv_categories": ["cs.LG", "cs.AI", "cs.CV", "cs.RO"],
            "keywords": ["world model", "video prediction", "model-based reinforcement learning"],
        },
        {
            "slug": "embodied-ai", "name": "具身智能", "weekday": 3,
            "arxiv_categories": ["cs.RO", "cs.AI", "cs.CV"],
            "keywords": ["embodied", "robot learning", "vision-language-action", "manipulation"],
        },
        {
            "slug": "video-generation", "name": "视频生成与 AI 漫剧", "weekday": 4,
            "arxiv_categories": ["cs.CV", "cs.GR", "cs.MM"],
            "keywords": ["video generation", "video diffusion", "text-to-video", "comic", "storyboard"],
        },
        {
            "slug": "weekly-picks", "name": "综合推荐（论文、课程、讲座）", "weekday": 5,
            "arxiv_categories": ["cs.AI", "cs.LG", "cs.CL", "cs.CV", "cs.RO"],
            "keywords": [],
        },
    ])

    sources = sa.table(
        "sources",
        sa.column("kind", sa.Text()),
        sa.column("name", sa.Text()),
        sa.column("url", sa.Text()),
    )
    op.bulk_insert(sources, [
        {"kind": "arxiv", "name": "arXiv API", "url": "https://export.arxiv.org/api/query"},
        {
            "kind": "hf_daily", "name": "Hugging Face Daily Papers",
            "url": "https://huggingface.co/api/daily_papers",
        },
    ])


def downgrade() -> None:
    """Drop the pipeline tables; permanently deletes collected items and digests."""
    for table in (
        "outbox_events", "job_runs", "digest_entries", "digests",
        "item_sightings", "items", "sources", "topics",
    ):
        op.drop_table(table)
