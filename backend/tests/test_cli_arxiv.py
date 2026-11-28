"""`nitobei arxiv-preview` against seeded topics; the arXiv client is replaced."""

import os
from datetime import UTC, datetime

import pytest
from alembic import command

from conftest import migrate
from nitobei import cli
from nitobei.collect.arxiv import ArxivError, ArxivPaper

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_TESTS") != "1",
    reason="Set RUN_POSTGRES_TESTS=1 to create and remove an isolated test database",
)

PAPER = ArxivPaper(
    arxiv_id="2611.34938", version=1, title="Tokenisation is not in APX",
    authors=("Violeta Kastreva",), abstract="...",
    published=datetime(2026, 11, 25, 18, 59, 38, tzinfo=UTC),
    updated=datetime(2026, 11, 25, 18, 59, 38, tzinfo=UTC),
    primary_category="cs.CL", categories=("cs.CL",),
    abs_url="https://arxiv.org/abs/2611.34938", pdf_url=None,
    doi=None, comment=None, journal_ref=None,
)


class FakeArxiv:
    def __init__(self, result):
        self.result = result
        self.calls = []
        self.closed = False

    def recent(self, categories, since, *, keywords=(), limit):
        self.calls.append((list(categories), since, list(keywords), limit))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def close(self):
        self.closed = True


@pytest.fixture
def db(migration_database, monkeypatch):
    migrate(migration_database, command.upgrade, "head")
    monkeypatch.setattr(cli, "create_database_engine", lambda: migration_database)
    return migration_database


def test_preview_uses_topic_categories(db, monkeypatch, capsys):
    fake = FakeArxiv([PAPER])
    monkeypatch.setattr(cli, "make_arxiv_client", lambda: fake)
    assert cli.main(["arxiv-preview", "llm", "--days", "3", "--limit", "5"]) == 0
    (categories, since, keywords, limit), = fake.calls
    assert categories == ["cs.CL", "cs.LG", "cs.AI"]
    assert keywords == [] and limit == 5
    assert abs((datetime.now(UTC) - since).total_seconds() - 3 * 86400) < 60
    assert fake.closed
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("LLM: 1 papers submitted since ")
    assert out[1].split()[:3] == ["2611.34938", "11-25", "cs.CL"]


def test_preview_with_keywords(db, monkeypatch):
    fake = FakeArxiv([])
    monkeypatch.setattr(cli, "make_arxiv_client", lambda: fake)
    assert cli.main(["arxiv-preview", "embodied-ai", "--keywords"]) == 0
    assert "robot learning" in fake.calls[0][2]


def test_preview_reports_failures(db, monkeypatch, capsys):
    fake = FakeArxiv(ArxivError("arXiv API error: bad query"))
    monkeypatch.setattr(cli, "make_arxiv_client", lambda: fake)
    assert cli.main(["arxiv-preview", "llm"]) == 1
    assert "arXiv request failed: arXiv API error: bad query" in capsys.readouterr().err
    assert fake.closed


def test_preview_unknown_topic(db, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_arxiv_client", lambda: pytest.fail("must not fetch"))
    assert cli.main(["arxiv-preview", "nope"]) == 1
    assert "Unknown topic: nope" in capsys.readouterr().err
