"""Shared disposable PostgreSQL database fixture; never cleans development data."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from sqlalchemy import text

from nitobei.database import create_database_engine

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
