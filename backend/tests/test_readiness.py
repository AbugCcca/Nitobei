"""Isolated HTTP tests: mocked engine, no real PostgreSQL connections."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError, TimeoutError

from nitobei import main


@pytest.fixture
def engine(monkeypatch):
    engine = MagicMock()
    monkeypatch.setattr(main, "create_database_engine", lambda: engine)
    return engine


def test_health_does_not_connect_to_database(engine):
    engine.connect.side_effect = AssertionError("Health must not access the database")
    with TestClient(main.app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "nitobei"}
    engine.connect.assert_not_called()


def test_ready_success_releases_connection_and_disposes_engine(engine):
    connection = engine.connect.return_value.__enter__.return_value
    connection.execute.return_value.scalar_one.return_value = 1
    with TestClient(main.app) as client:
        response = client.get("/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok"}
        assert str(connection.execute.call_args.args[0]) == "SELECT 1"
        engine.connect.return_value.__exit__.assert_called_once()
        engine.dispose.assert_not_called()
    engine.dispose.assert_called_once()


@pytest.mark.parametrize("failure_stage", ["connect", "execute"])
def test_ready_failure_is_sanitized_and_can_recover(engine, caplog, failure_stage):
    secret = "postgresql://test:synthetic-secret@private-host/test"
    error = OperationalError("SELECT 1", {}, Exception(secret))
    connection = engine.connect.return_value.__enter__.return_value
    failing_call = engine.connect if failure_stage == "connect" else connection.execute
    failing_call.side_effect = error
    with TestClient(main.app) as client:
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable", "database": "unavailable"}
        assert secret not in response.text + caplog.text
        if failure_stage == "execute":
            engine.connect.return_value.__exit__.assert_called_once()
        assert client.get("/health").status_code == 200
        failing_call.side_effect = None
        connection.execute.return_value.scalar_one.return_value = 1
        assert client.get("/ready").status_code == 200


def test_pool_timeout_returns_503(engine):
    engine.connect.side_effect = TimeoutError("Synthetic pool timeout")
    with TestClient(main.app) as client:
        assert client.get("/ready").status_code == 503
