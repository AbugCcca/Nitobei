"""Real document transactions in an opt-in, disposable PostgreSQL database."""

import os
from datetime import datetime

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text

from nitobei import main
from conftest import migrate

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_TESTS") != "1",
    reason="Set RUN_POSTGRES_TESTS=1 to use an isolated PostgreSQL database",
)


@pytest.fixture
def client(migration_database, monkeypatch):
    migrate(migration_database, command.upgrade, "head")
    monkeypatch.setattr(main, "create_database_engine", lambda: migration_database)
    with TestClient(main.app) as client:
        yield client


def test_create_list_and_persisted_url(client, migration_database):
    assert client.get("/documents").json() == []
    created = []
    for payload in [
        {"title": "  First document  ", "source_url": "https://example.com"},
        {"title": "Second document", "source_url": None},
        {"title": "Third document"},
        {"title": "HTTP source", "source_url": "http://example.com/page"},
    ]:
        response = client.post("/documents", json=payload)
        assert response.status_code == 201
        row = response.json()
        assert set(row) == {"id", "title", "source_url", "created_at"}
        assert row["title"] == payload["title"].strip()
        assert isinstance(row["id"], int)
        assert datetime.fromisoformat(row["created_at"]).utcoffset() is not None
        created.append(row)
    response = client.get("/documents")
    assert response.status_code == 200
    assert response.json() == sorted(created, key=lambda row: row["id"])
    with migration_database.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM documents")) == 4
        assert connection.scalar(text("SELECT source_url FROM documents ORDER BY id LIMIT 1")) == "https://example.com/"
    assert created[1]["source_url"] is None and created[2]["source_url"] is None


@pytest.mark.parametrize("payload", [
    {}, {"title": " \t\n "}, {"title": None},
    {"title": "Invalid URL", "source_url": "not-a-url"},
    {"title": "Invalid scheme", "source_url": "ftp://example.com/file"},
    {"title": "Missing host", "source_url": "https://"},
    {"title": "Empty URL", "source_url": ""},
    {"title": "Extra field", "id": 123},
])
def test_validation_rejects_without_inserting(client, migration_database, payload):
    assert client.post("/documents", json=payload).status_code == 422
    with migration_database.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM documents")) == 0


def test_detail_and_literal_import_route(client):
    original = "  <h1>Plain text</h1>\r\nsecond line  "
    imported = client.post('/documents/import', data={'title': 'Imported'},
                           files={'file': ('note.txt', original.encode(), 'text/plain')})
    assert imported.status_code == 201
    metadata = imported.json()
    response = client.get(f"/documents/{metadata['id']}")
    assert response.status_code == 200
    assert response.json() == {**metadata, 'content': original}
    old = client.post('/documents', json={'title': 'Metadata'}).json()
    assert client.get(f"/documents/{old['id']}").json() == {**old, 'content': None}
    assert client.get('/documents').json() == [metadata, old]
    assert client.get('/documents/2147483647').status_code == 404
    assert client.post('/documents/import', data={'title': 'Invalid'},
                       files={'file': ('note.pdf', b'Text', 'text/plain')}).status_code == 415


@pytest.mark.parametrize('document_id', ['abc', '0', '-1', '1.5', '2147483648', 'import'])
def test_invalid_detail_id(client, document_id):
    assert client.get(f'/documents/{document_id}').status_code == 422
