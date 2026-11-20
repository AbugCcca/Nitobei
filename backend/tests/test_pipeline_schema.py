"""Pipeline tables (milestone 1) in a disposable PostgreSQL database."""

import os
from datetime import date

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from conftest import migrate
from nitobei.models import Base
from test_migrations import PIPELINE_TABLES

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_TESTS") != "1",
    reason="Set RUN_POSTGRES_TESTS=1 to create and remove an isolated test database",
)
DOCUMENTS_REVISION = "65e8857bcc52"


@pytest.fixture
def db(migration_database):
    migrate(migration_database, command.upgrade, "head")
    return migration_database


def assert_rejected(engine, sql, sqlstate, **params):
    with pytest.raises(IntegrityError) as error:
        with engine.begin() as connection:
            connection.execute(text(sql), params)
    assert error.value.orig.sqlstate == sqlstate


def insert_item(connection, key="arxiv:2611.01234", arxiv_id="2611.01234"):
    return connection.scalar(text("""
        INSERT INTO items (canonical_key, kind, arxiv_id, title)
        VALUES (:key, 'paper', :arxiv_id, 'Probe paper') RETURNING id
    """), {"key": key, "arxiv_id": arxiv_id})


def test_models_match_migrated_schema(db):
    with db.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True}), Base.metadata
        )
    assert diff == []


def test_seeded_topics_and_sources(db):
    with db.connect() as connection:
        topics = connection.execute(text(
            "SELECT weekday, slug, enabled FROM topics ORDER BY weekday"
        )).all()
        sources = connection.execute(text("SELECT kind FROM sources ORDER BY kind")).scalars().all()
    assert [tuple(row) for row in topics] == [
        (1, "llm", True),
        (2, "world-models", True),
        (3, "embodied-ai", True),
        (4, "video-generation", True),
        (5, "weekly-picks", True),
    ]
    assert sources == ["arxiv", "hf_daily"]


def test_topic_weekday_rules(db):
    assert_rejected(db, "INSERT INTO topics (slug, name, weekday) VALUES ('x', 'X', 8)", "23514")
    # Monday already has an enabled topic.
    assert_rejected(db, "INSERT INTO topics (slug, name, weekday) VALUES ('x', 'X', 1)", "23505")
    with db.begin() as connection:
        connection.execute(text(
            "INSERT INTO topics (slug, name, weekday, enabled) VALUES ('spare', 'Spare', 1, false)"
        ))
    assert_rejected(db, "INSERT INTO topics (slug, name) VALUES ('llm', 'Duplicate slug')", "23505")


def test_items_store_one_unversioned_arxiv_id(db):
    with db.begin() as connection:
        insert_item(connection)
    assert_rejected(db, """
        INSERT INTO items (canonical_key, kind, arxiv_id, title)
        VALUES ('arxiv:2611.09999v2', 'paper', '2611.09999v2', 'Versioned')
    """, "23514")
    assert_rejected(db, """
        INSERT INTO items (canonical_key, kind, arxiv_id, title)
        VALUES ('other-key', 'paper', '2611.01234', 'Same paper')
    """, "23505")
    assert_rejected(db, """
        INSERT INTO items (canonical_key, kind, title, content_sha256)
        VALUES ('url:x', 'article', 'Bad hash', 'not-a-hash')
    """, "23514")


def test_sightings_are_idempotent_per_day_and_follow_items(db):
    with db.begin() as connection:
        item_id = insert_item(connection)
        source_id = connection.scalar(text("SELECT id FROM sources WHERE kind = 'arxiv'"))
        sighting = "INSERT INTO item_sightings (item_id, source_id, seen_on) VALUES (:i, :s, :d)"
        connection.execute(text(sighting), {"i": item_id, "s": source_id, "d": date(2026, 11, 20)})
        connection.execute(text(sighting), {"i": item_id, "s": source_id, "d": date(2026, 11, 21)})
    assert_rejected(db, sighting, "23505", i=item_id, s=source_id, d=date(2026, 11, 20))
    # A source that has sightings cannot be deleted by accident.
    assert_rejected(db, "DELETE FROM sources WHERE id = :s", "23001", s=source_id)
    with db.begin() as connection:
        connection.execute(text("DELETE FROM items WHERE id = :i"), {"i": item_id})
        assert connection.scalar(text("SELECT count(*) FROM item_sightings")) == 0


def test_digest_and_entry_rules(db):
    with db.begin() as connection:
        item_id = insert_item(connection)
        digest_id = connection.scalar(text("""
            INSERT INTO digests (kind, digest_date) VALUES ('daily', '2026-11-20') RETURNING id
        """))
        connection.execute(text("""
            INSERT INTO digest_entries (digest_id, item_id, rank, citations)
            VALUES (:d, :i, 1, '["arxiv:2611.01234"]')
        """), {"d": digest_id, "i": item_id})
    assert_rejected(db, "INSERT INTO digests (kind, digest_date) VALUES ('daily', '2026-11-20')", "23505")
    assert_rejected(db, "UPDATE digests SET status = 'ready' WHERE id = :d", "23514", d=digest_id)
    assert_rejected(db, """
        INSERT INTO digest_entries (digest_id, item_id, rank) VALUES (:d, :i, 2)
    """, "23505", d=digest_id, i=item_id)
    assert_rejected(db, """
        INSERT INTO digest_entries (digest_id, item_id, rank, citations) VALUES (:d, :i, 0, '{}')
    """, "23514", d=digest_id, i=item_id)
    # Items referenced by a digest cannot be deleted; deleting the digest removes its entries.
    assert_rejected(db, "DELETE FROM items WHERE id = :i", "23001", i=item_id)
    with db.begin() as connection:
        connection.execute(text("DELETE FROM digests WHERE id = :d"), {"d": digest_id})
        assert connection.scalar(text("SELECT count(*) FROM digest_entries")) == 0


def test_job_step_cannot_run_twice_at_once(db):
    start = "INSERT INTO job_runs (job, run_date, step, status) VALUES ('daily', '2026-11-20', 'collect', 'running')"
    with db.begin() as connection:
        run_id = connection.scalar(text(start + " RETURNING id"))
    assert_rejected(db, start, "23505")
    assert_rejected(db, "UPDATE job_runs SET status = 'failed' WHERE id = :r", "23514", r=run_id)
    with db.begin() as connection:
        connection.execute(text("""
            UPDATE job_runs SET status = 'failed', finished_at = now(), error = 'timeout' WHERE id = :r
        """), {"r": run_id})
        # Once the first attempt has finished, a retry may start.
        connection.execute(text("""
            INSERT INTO job_runs (job, run_date, step, status, attempt)
            VALUES ('daily', '2026-11-20', 'collect', 'running', 2)
        """))


def test_outbox_events_are_deduplicated(db):
    event = """
        INSERT INTO outbox_events (event_type, dedupe_key, payload)
        VALUES ('digest.ready', 'digest.ready:daily:2026-11-20', '{"digest_id": 1}')
    """
    with db.begin() as connection:
        connection.execute(text(event))
    assert_rejected(db, event, "23505")
    assert_rejected(db, """
        INSERT INTO outbox_events (event_type, dedupe_key, payload) VALUES ('x', 'y', '[]')
    """, "23514")


def test_downgrade_keeps_documents_and_reupgrade_reseeds(db):
    with db.begin() as connection:
        connection.execute(text("INSERT INTO documents (title) VALUES ('Kept')"))
    migrate(db, command.downgrade, DOCUMENTS_REVISION)
    tables = set(inspect(db).get_table_names())
    assert tables & PIPELINE_TABLES == set()
    with db.connect() as connection:
        assert connection.scalar(text("SELECT title FROM documents")) == "Kept"
    migrate(db, command.upgrade, "head")
    with db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM topics")) == 5


def test_cli_lists_seeded_topics(db, monkeypatch, capsys):
    from nitobei import cli

    monkeypatch.setattr(cli, "create_database_engine", lambda: db)
    assert cli.main(["topics"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[:2] for line in lines] == [
        ["Mon", "llm"], ["Tue", "world-models"], ["Wed", "embodied-ai"],
        ["Thu", "video-generation"], ["Fri", "weekly-picks"],
    ]
