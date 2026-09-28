"""Opt-in real PostgreSQL tests in a freshly created disposable database."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from database import create_database_engine

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_TESTS") != "1",
    reason="Set RUN_POSTGRES_TESTS=1 to create and remove an isolated test database",
)
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def migration_database(monkeypatch):
    # Never downgrade or drop the configured development database.
    admin = create_database_engine()
    name = "nitobei_migration_test_" + uuid4().hex
    engine = None
    created = False
    try:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f'CREATE DATABASE "{name}" TEMPLATE template0'))
        created = True
        monkeypatch.setenv("POSTGRES_DB", name)
        engine = create_database_engine()
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT current_database()")) == name
        yield engine
    finally:
        if engine is not None:
            engine.dispose()
        try:
            if created:
                # The name is generated above; no pre-existing database is removed.
                with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                    connection.execute(text(f'DROP DATABASE "{name}"'))
        finally:
            admin.dispose()


def migrate(engine, action, revision):
    config = Config(str(ROOT / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        action(config, revision)


def test_postgresql_schema_constraints_and_migration_round_trip(migration_database):
    engine = migration_database
    migrate(engine, command.upgrade, "head")
    expected_revision = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_current_head()

    with engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() == expected_revision
        columns = connection.execute(text("""
            SELECT column_name, data_type, is_nullable, is_identity, column_default
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'documents'
            ORDER BY ordinal_position
        """)).all()
        assert [tuple(row[:4]) for row in columns] == [
            ("id", "integer", "NO", "YES"),
            ("title", "text", "NO", "NO"),
            ("source_url", "text", "YES", "NO"),
            ("created_at", "timestamp with time zone", "NO", "NO"),
        ]
        assert columns[3].column_default == "now()"
        assert connection.scalar(text("""
            SELECT count(*) FROM pg_indexes
            WHERE schemaname = 'public' AND tablename = 'documents'
        """)) == 1  # PostgreSQL automatically creates the primary-key index.

    inspector = inspect(engine)
    assert set(inspector.get_table_names()) == {"documents", "alembic_version"}
    assert inspector.get_pk_constraint("documents")["constrained_columns"] == ["id"]
    assert inspector.get_foreign_keys("documents") == []
    assert inspector.get_check_constraints("documents") == []

    # Raw SQL proves the defaults are provided by PostgreSQL, not Python.
    with engine.begin() as connection:
        row = connection.execute(text("""
            INSERT INTO documents (title) VALUES ('Migration probe')
            RETURNING id, source_url, created_at, CURRENT_TIMESTAMP AS database_now
        """)).one()
        assert isinstance(row.id, int) and row.id > 0
        assert row.source_url is None
        assert row.created_at.utcoffset() is not None
        assert row.created_at == row.database_now
        empty_id = connection.scalar(text("INSERT INTO documents (title) VALUES ('') RETURNING id"))
        assert empty_id != row.id  # NOT NULL intentionally allows empty strings.

    for sql, params, sqlstate in [
        ("INSERT INTO documents (title) VALUES (NULL)", {}, "23502"),
        ("INSERT INTO documents (title, created_at) VALUES ('probe', NULL)", {}, "23502"),
        ("INSERT INTO documents (id, title) VALUES (:id, 'duplicate')", {"id": row.id}, "23505"),
    ]:
        with pytest.raises(IntegrityError) as error:
            with engine.begin() as connection:
                connection.execute(text(sql), params)
        assert error.value.orig.sqlstate == sqlstate

    # This destroys the probe rows, exclusively in the newly created database.
    migrate(engine, command.downgrade, "base")
    assert not inspect(engine).has_table("documents")
    with engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() is None

    migrate(engine, command.upgrade, "head")
    with engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() == expected_revision
        assert connection.scalar(text("SELECT count(*) FROM documents")) == 0
        assert connection.scalar(text("""
            INSERT INTO documents (title) VALUES ('After re-upgrade') RETURNING id
        """)) > 0
        # No commit: this final probe is rolled back on context exit.
