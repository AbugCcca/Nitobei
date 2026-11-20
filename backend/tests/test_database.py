"""Configuration tests use synthetic credentials and never connect to PostgreSQL."""

import pytest

from nitobei import database


@pytest.fixture
def configured_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "ENV_FILE", tmp_path / ".env")
    for key, value in {
        "POSTGRES_DB": "test_db",
        "POSTGRES_USER": "test_user",
        "POSTGRES_PASSWORD": "synthetic-password",
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5432",
    }.items():
        monkeypatch.setenv(key, value)


def test_special_password_characters_reach_driver_unchanged(configured_environment, monkeypatch):
    password = "synthetic@:/?#%+ ${DO_NOT_EXPAND}"
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    engine = database.create_database_engine()
    try:
        _, kwargs = engine.dialect.create_connect_args(engine.url)
        assert kwargs["password"] == password
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["dbname"] == "test_db"
    finally:
        engine.dispose()


def test_dotenv_is_literal_and_process_environment_wins(configured_environment, monkeypatch):
    monkeypatch.delenv("POSTGRES_PASSWORD")
    database.ENV_FILE.write_text(
        "POSTGRES_PASSWORD='synthetic@/${DO_NOT_EXPAND}'\n"
        "POSTGRES_HOST=should-not-override\n"
    )
    url = database.database_url()
    assert url.password == "synthetic@/${DO_NOT_EXPAND}"
    assert url.host == "127.0.0.1"


@pytest.mark.parametrize("key", ["POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"])
def test_missing_configuration_fails_without_showing_values(configured_environment, monkeypatch, key):
    monkeypatch.setenv(key, "")
    with pytest.raises(ValueError, match=f"Set {key}"):
        database.database_url()


@pytest.mark.parametrize("port", ["not-a-port", "0", "65536"])
def test_invalid_port_is_rejected(configured_environment, monkeypatch, port):
    monkeypatch.setenv("POSTGRES_PORT", port)
    with pytest.raises(ValueError, match="POSTGRES_PORT must be an integer from 1 to 65535"):
        database.database_url()
