"""Simulated failures verify status classification and session cleanup."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from psycopg import OperationalError as PsycopgOperationalError
from psycopg.errors import QueryCanceled, UndefinedTable
from sqlalchemy.exc import OperationalError, ProgrammingError, IntegrityError, TimeoutError

from nitobei import documents
from nitobei import main


@pytest.mark.parametrize("error, expected", [
    (OperationalError("secret SQL", {}, PsycopgOperationalError("private connection")), 503),
    (TimeoutError("private pool details"), 503),
    (ProgrammingError("secret SQL", {}, UndefinedTable("private schema")), 500),
    (IntegrityError("secret SQL", {}, Exception("private constraint")), 500),
    (OperationalError("secret SQL", {}, QueryCanceled("private query")), 500),
    (RuntimeError("private programming error"), 500),
])
@pytest.mark.parametrize("method", ["get", "post", "import", "detail"])
def test_failures_are_classified_and_sessions_closed(monkeypatch, caplog, error, expected, method):
    engine = MagicMock()
    session = MagicMock()
    factory = MagicMock()
    factory.return_value.__enter__.return_value = session
    monkeypatch.setattr(main, "create_database_engine", lambda: engine)
    monkeypatch.setattr(documents, "Session", factory)
    session.scalars.side_effect = error
    session.scalar.side_effect = error
    session.flush.side_effect = error
    with TestClient(main.app, raise_server_exceptions=False) as client:
        if method == "detail":
            response = client.get("/documents/1")
        elif method == "import":
            response = client.post("/documents/import", data={"title": "Probe"},
                                   files={"file": ("probe.txt", b"Text", "text/plain")})
        else:
            response = client.get("/documents") if method == "get" else client.post("/documents", json={"title": "Probe"})
        assert response.status_code == expected
        assert "private" not in response.text + caplog.text
        assert "secret SQL" not in response.text + caplog.text
        assert client.get("/health").status_code == 200
    session.rollback.assert_called_once()
    session.commit.assert_not_called()
    factory.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize("importing", [False, True])
def test_commit_failure_does_not_return_201(monkeypatch, importing):
    from datetime import datetime, timezone

    session = MagicMock()
    factory = MagicMock()
    factory.return_value.__enter__.return_value = session
    monkeypatch.setattr(documents, "Session", factory)
    monkeypatch.setattr(main, "create_database_engine", MagicMock())
    def generated_values():
        document = session.add.call_args.args[0]
        document.id = 1
        document.created_at = datetime.now(timezone.utc)
    session.flush.side_effect = generated_values
    session.commit.side_effect = OperationalError("COMMIT", {}, PsycopgOperationalError("unavailable"))
    with TestClient(main.app) as client:
        response = (
            client.post("/documents/import", data={"title": "Probe"},
                        files={"file": ("probe.txt", b"Text", "text/plain")})
            if importing else client.post("/documents", json={"title": "Probe"})
        )
        assert response.status_code == 503
    session.rollback.assert_called_once()
    factory.return_value.__exit__.assert_called_once()
