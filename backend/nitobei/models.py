"""Database schema declarations; changes are applied only through Alembic.

Keep these in step with backend/migrations/versions/: test_pipeline_schema.py
fails when the models and the migrated database differ.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def created_at_column() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def updated_at_column() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


def text_array_column() -> Mapped[list[str]]:
    return mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'"))


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True, deferred=True)
    created_at: Mapped[datetime] = created_at_column()


class Topic(Base):
    """A daily theme: which arXiv categories and keywords to collect on which weekday."""

    __tablename__ = "topics"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_topics_slug"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_topics_weekday_iso"),
        Index(
            "uq_topics_enabled_weekday", "weekday", unique=True,
            postgresql_where=text("enabled AND weekday IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    weekday: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)  # ISO: 1 = Monday
    arxiv_categories: Mapped[list[str]] = text_array_column()
    keywords: Mapped[list[str]] = text_array_column()
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("kind", "url", name="uq_sources_kind_url"),
        CheckConstraint("kind IN ('arxiv', 'hf_daily', 'rss')", name="ck_sources_kind"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()


class Item(Base):
    """One paper or article, stored once no matter how many sources list it."""

    __tablename__ = "items"
    __table_args__ = (
        UniqueConstraint("canonical_key", name="uq_items_canonical_key"),
        UniqueConstraint("arxiv_id", name="uq_items_arxiv_id"),
        CheckConstraint("kind IN ('paper', 'article')", name="ck_items_kind"),
        CheckConstraint("arxiv_id !~ 'v[0-9]+$'", name="ck_items_arxiv_id_unversioned"),
        CheckConstraint("content_sha256 ~ '^[0-9a-f]{64}$'", name="ck_items_content_sha256_hex"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    canonical_key: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    arxiv_id: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    authors: Mapped[list[str]] = text_array_column()
    abstract: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    pdf_url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pdf_path: Mapped[str | None] = mapped_column(Text)
    content_sha256: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()
    # arXiv categories, primary first (added by migration b7e1f3a2c4d5).
    categories: Mapped[list[str]] = text_array_column()


class ItemSighting(Base):
    """Where and on which day an item appeared, with that source's popularity."""

    __tablename__ = "item_sightings"
    __table_args__ = (
        UniqueConstraint("item_id", "source_id", "seen_on", name="uq_item_sightings_daily"),
        CheckConstraint("popularity >= 0", name="ck_item_sightings_popularity"),
        Index("ix_item_sightings_seen_on", "seen_on"),
        Index("ix_item_sightings_source_id", "source_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False
    )
    seen_on: Mapped[date] = mapped_column(Date, nullable=False)
    seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    popularity: Mapped[int | None] = mapped_column(Integer)
    source_url: Mapped[str | None] = mapped_column(Text)


class Digest(Base):
    __tablename__ = "digests"
    __table_args__ = (
        UniqueConstraint("kind", "digest_date", name="uq_digests_kind_date"),
        CheckConstraint("kind IN ('daily', 'weekly')", name="ck_digests_kind"),
        CheckConstraint("status IN ('draft', 'ready', 'failed')", name="ck_digests_status"),
        CheckConstraint("(status = 'ready') = (ready_at IS NOT NULL)", name="ck_digests_ready_at"),
        Index("ix_digests_topic_id", "topic_id"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    digest_date: Mapped[date] = mapped_column(Date, nullable=False)
    topic_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class DigestEntry(Base):
    __tablename__ = "digest_entries"
    __table_args__ = (
        UniqueConstraint("digest_id", "rank", name="uq_digest_entries_rank"),
        UniqueConstraint("digest_id", "item_id", name="uq_digest_entries_item"),
        CheckConstraint("rank >= 1", name="ck_digest_entries_rank"),
        CheckConstraint("jsonb_typeof(citations) = 'array'", name="ck_digest_entries_citations"),
        Index("ix_digest_entries_item_id", "item_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    digest_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("digests.id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    rank: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'")
    )
    created_at: Mapped[datetime] = created_at_column()


class JobRun(Base):
    """One attempt at one pipeline step, so a failed run can resume where it stopped."""

    __tablename__ = "job_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'skipped')", name="ck_job_runs_status"
        ),
        CheckConstraint("attempt >= 1", name="ck_job_runs_attempt"),
        CheckConstraint(
            "(status = 'running') = (finished_at IS NULL)", name="ck_job_runs_finished_at"
        ),
        CheckConstraint("finished_at >= started_at", name="ck_job_runs_time_order"),
        Index("ix_job_runs_job_date_step", "job", "run_date", "step"),
        Index(
            "uq_job_runs_one_running", "job", "run_date", "step", unique=True,
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    job: Mapped[str] = mapped_column(Text, nullable=False)
    run_date: Mapped[date] = mapped_column(Date, nullable=False)
    step: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )


class OutboxEvent(Base):
    """Events for Hive, written in the same transaction as the data they describe."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_outbox_events_dedupe_key"),
        CheckConstraint("jsonb_typeof(payload) = 'object'", name="ck_outbox_events_payload"),
        Index(
            "ix_outbox_events_unpublished", "created_at",
            postgresql_where=text("published_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = created_at_column()
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
