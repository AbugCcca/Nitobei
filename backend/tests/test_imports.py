"""Real PostgreSQL import validation plus a bounded-read resource check."""

import os
from io import BytesIO
from unittest.mock import Mock

import pytest
from alembic import command
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient
from sqlalchemy import text

from nitobei import main
from conftest import migrate
from nitobei.documents import MAX_CONTENT_BYTES, read_text_upload


@pytest.fixture
def client(migration_database, monkeypatch):
    migrate(migration_database, command.upgrade, "head")
    monkeypatch.setattr(main, "create_database_engine", lambda: migration_database)
    with TestClient(main.app) as client:
        yield client


postgres = pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_TESTS") != "1", reason="Requires isolated PostgreSQL",
)


@postgres
def test_import_preserves_text_and_metadata_contract(client, migration_database):
    content = "  Technical note\r\n\n  中文 café\t \n"
    response = client.post("/documents/import", data={"title": "  Note  "},
                           files={"file": ("note.TXT", b"\xef\xbb\xbf" + content.encode(), "application/octet-stream")})
    assert response.status_code == 201
    row = response.json()
    assert set(row) == {"id", "title", "source_url", "created_at"}
    assert row["title"] == "Note" and row["source_url"] is None
    with migration_database.connect() as connection:
        assert connection.scalar(text("SELECT content FROM documents WHERE id=:id"), row) == content
    legacy = client.post("/documents", json={"title": "Metadata only"})
    assert legacy.status_code == 201
    assert client.get("/documents").json() == [row, legacy.json()]
    with migration_database.connect() as connection:
        assert connection.scalar(text("SELECT content FROM documents WHERE id=:id"), legacy.json()) is None


@postgres
@pytest.mark.parametrize("title,name,body,status", [
    (" \t\n", "note.txt", b"Text", 422),
    ("Note", "note.txt", b"", 422),
    ("Note", "note.txt", b" \t\r\n", 422),
    ("Note", "note.txt", b"\xef\xbb\xbf", 422),
    ("Note", "note.txt", b"\xff", 422),
    ("Note", "note.txt", b"text\x00text", 422),
    ("Note", "note.pdf", b"Text", 415),
    ("Note", "note.txt", b"x" * (MAX_CONTENT_BYTES + 1), 413),
])
def test_rejected_import_never_inserts(client, migration_database, title, name, body, status):
    response = client.post("/documents/import", data={"title": title},
                           files={"file": (name, body, "text/plain")})
    assert response.status_code == status
    with migration_database.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM documents")) == 0


@postgres
@pytest.mark.parametrize("size", [MAX_CONTENT_BYTES - 1, MAX_CONTENT_BYTES])
def test_byte_size_boundary(client, migration_database, size):
    # Multibyte characters demonstrate that the boundary counts bytes.
    body = "é".encode() * (size // 2) + b"x" * (size % 2)
    response = client.post("/documents/import", data={"title": "Boundary"},
                           files={"file": ("boundary.txt", body, "text/plain")})
    assert response.status_code == 201
    with migration_database.connect() as connection:
        assert connection.scalar(text("SELECT octet_length(content) FROM documents")) == size


def test_reader_is_bounded_and_closes_file():
    stream = Mock(wraps=BytesIO(b"Text"))
    upload = UploadFile(filename="note.txt", file=stream)
    assert read_text_upload(upload) == "Text"
    stream.read.assert_called_once_with(MAX_CONTENT_BYTES + 1)
    stream.close.assert_called_once()


@pytest.mark.parametrize("name,body,status", [
    ("note.pdf", b"Text", 415), ("note.txt", b"\xff", 422),
    ("note.txt", b"x" * (MAX_CONTENT_BYTES + 1), 413),
])
def test_reader_closes_rejected_uploads(name, body, status):
    stream = BytesIO(body)
    with pytest.raises(HTTPException) as error:
        read_text_upload(UploadFile(filename=name, file=stream))
    assert error.value.status_code == status
    assert stream.closed


@postgres
def test_content_migration_preserves_existing_record(migration_database):
    engine = migration_database
    migrate(engine, command.upgrade, "331194f5b744")
    with engine.begin() as connection:
        old_id = connection.scalar(text("INSERT INTO documents(title) VALUES ('Existing') RETURNING id"))
    migrate(engine, command.upgrade, "head")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT title, content FROM documents WHERE id=:id"), {"id": old_id}).one() == ("Existing", None)
