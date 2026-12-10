"""`nitobei run daily` (plan -> collect) against a migrated, disposable database.

The arXiv client is replaced by one that answers ranges like arXiv does; the
clock is fixed. Covers idempotency, resuming after a failure (including after
`--rerun plan`), abandoned runs, the advisory lock, complete collection of each
day and per-topic windows.
"""

import os
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from conftest import migrate
from nitobei import cli
from nitobei.collect.arxiv import ArxivError, ArxivPaper, IncompleteResults, RangeResult, RangeTooLarge
from nitobei.models import Item, ItemSighting, JobRun, Source
from nitobei.pipeline import daily
from nitobei.pipeline.runner import AlreadyRunning

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_TESTS") != "1",
    reason="Set RUN_POSTGRES_TESTS=1 to create and remove an isolated test database",
)

MONDAY = date(2026, 11, 30)
MONDAY_RUN = datetime(2026, 11, 30, 10, 41, tzinfo=UTC)  # 05:41 in New York
WEEK = timedelta(days=7)


def paper(arxiv_id: str, title: str = "A paper", day: int = 29, month: int = 11) -> ArxivPaper:
    moment = datetime(2026, month, day, 15, 0, tzinfo=UTC)
    return ArxivPaper(
        arxiv_id=arxiv_id, version=1, title=title, authors=("Ada", "Lin"),
        abstract="An abstract.", published=moment, updated=moment,
        primary_category="cs.CL", categories=("cs.CL", "cs.LG"),
        abs_url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=f"https://arxiv.org/pdf/{arxiv_id}v1",
        doi=None, comment=None, journal_ref=None,
    )


class FakeArxiv:
    """Stands in for ArxivClient: each range returns the papers submitted in it.

    `error` is raised on every request, or only from request number `fail_on`.
    """

    def __init__(self, papers=(), error=None, fail_on=0):
        self.papers = list(papers)
        self.error = error
        self.fail_on = fail_on
        self.calls = []
        self.closed = 0

    def __call__(self):  # used as the client factory
        return self

    def fetch_range(self, categories, since, until, *, keywords=(), max_papers):
        self.calls.append({
            "categories": list(categories), "since": since, "until": until,
            "keywords": list(keywords), "max_papers": max_papers,
        })
        if self.error is not None and len(self.calls) > self.fail_on:
            raise self.error
        found = [p for p in self.papers if since <= p.published < until]
        return RangeResult(papers=found, total=len(found))

    @property
    def window(self):
        return self.calls[0]["since"], self.calls[-1]["until"]

    def close(self):
        self.closed += 1


@pytest.fixture
def db(migration_database):
    migrate(migration_database, command.upgrade, "head")
    return migration_database


def run(db, fake, run_date=MONDAY, clock=MONDAY_RUN, rerun_from=None):
    return daily.run_daily(db, run_date, fake, rerun_from=rerun_from, clock=lambda: clock)


def count(db, model) -> int:
    with Session(db) as session:
        return session.scalar(select(func.count()).select_from(model))


def runs(db, run_date=MONDAY):
    with Session(db) as session:
        return [
            (row.step, row.attempt, row.status)
            for row in session.scalars(
                select(JobRun).where(JobRun.run_date == run_date).order_by(JobRun.id)
            )
        ]


def statuses(report):
    return [s.status for s in report.steps]


def test_monday_collects_the_llm_topic_day_by_day(db):
    fake = FakeArxiv([paper("2611.00001"), paper("2611.00002", "Second", day=24)])
    report = run(db, fake)

    assert report.ok
    assert statuses(report) == ["succeeded", "succeeded"]
    assert fake.window == (MONDAY_RUN - WEEK, MONDAY_RUN)  # first run of this topic
    assert len(fake.calls) == 7  # one complete request series per day
    assert all(c["until"] - c["since"] <= timedelta(days=1) for c in fake.calls)
    call = fake.calls[0]
    assert call["categories"] == ["cs.CL", "cs.LG", "cs.AI"]
    assert "large language model" in call["keywords"]  # keywords are required
    assert call["max_papers"] == daily.MAX_PAPERS_PER_SEGMENT
    assert fake.closed == 1
    detail = report.steps[1].detail
    assert detail["topic"] == "llm"
    assert (detail["fetched"], detail["new_items"], detail["new_sightings"]) == (2, 2, 2)
    assert [d["total"] for d in detail["segments"]] == [0, 1, 0, 0, 0, 0, 1]

    with Session(db) as session:
        item = session.scalar(select(Item).where(Item.arxiv_id == "2611.00001"))
        assert item.canonical_key == "arxiv:2611.00001"
        assert item.kind == "paper"
        assert item.categories == ["cs.CL", "cs.LG"]
        assert item.authors == ["Ada", "Lin"]
        assert item.url == "https://arxiv.org/abs/2611.00001"
        sighting = session.scalar(select(ItemSighting).where(ItemSighting.item_id == item.id))
        assert sighting.seen_on == MONDAY
        assert sighting.source_url == item.url
        source = session.scalar(select(Source).where(Source.kind == "arxiv"))
        assert source.last_fetched_at is not None
    assert runs(db) == [("plan", 1, "succeeded"), ("collect", 1, "succeeded")]


def test_running_the_same_day_twice_changes_nothing(db):
    run(db, FakeArxiv([paper("2611.00001"), paper("2611.00002")]))
    again = FakeArxiv(error=AssertionError("finished steps must not fetch again"))
    report = run(db, again)

    assert report.ok
    assert statuses(report) == ["reused", "reused"]
    assert again.calls == []
    assert count(db, Item) == 2 and count(db, ItemSighting) == 2
    assert runs(db) == [("plan", 1, "succeeded"), ("collect", 1, "succeeded")]


def test_rerun_collect_is_idempotent_and_updates_changed_papers(db):
    first = [paper("2611.00001"), paper("2611.00002")]
    run(db, FakeArxiv(first))

    same = run(db, FakeArxiv(first), rerun_from="collect")
    assert statuses(same) == ["reused", "succeeded"]
    detail = same.steps[1].detail
    assert (detail["fetched"], detail["new_items"], detail["updated_items"],
            detail["new_sightings"]) == (2, 0, 0, 0)

    revised = [replace(first[0], version=2, abstract="Revised abstract."), first[1]]
    changed = run(db, FakeArxiv(revised), rerun_from="collect")
    assert changed.steps[1].detail["updated_items"] == 1
    assert count(db, Item) == 2 and count(db, ItemSighting) == 2
    with Session(db) as session:
        assert session.scalar(
            select(Item.abstract).where(Item.arxiv_id == "2611.00001")
        ) == "Revised abstract."
    assert runs(db)[-1] == ("collect", 3, "succeeded")


def test_a_failed_collect_resumes_without_replanning(db):
    failing = FakeArxiv(error=ArxivError("arXiv API returned HTTP 503"))
    report = run(db, failing)
    assert not report.ok
    assert report.steps[-1].status == "failed"
    assert report.steps[-1].error == "ArxivError: arXiv API returned HTTP 503"
    assert failing.closed == 1
    assert count(db, Item) == 0

    report = run(db, FakeArxiv([paper("2611.00001")]))
    assert report.ok
    assert statuses(report) == ["reused", "succeeded"]
    assert runs(db) == [
        ("plan", 1, "succeeded"), ("collect", 1, "failed"), ("collect", 2, "succeeded"),
    ]
    with Session(db) as session:
        failed = session.scalar(select(JobRun).where(JobRun.status == "failed"))
        assert failed.error.startswith("ArxivError") and failed.finished_at is not None


def test_failure_after_rerun_plan_is_not_hidden_by_an_older_success(db):
    """Review finding 1: success, `--rerun plan`, collect fails, then a normal run."""
    run(db, FakeArxiv([paper("2611.00001")]))
    failed = run(db, FakeArxiv(error=ArxivError("HTTP 503")), rerun_from="plan")
    assert statuses(failed) == ["succeeded", "failed"]

    resumed = FakeArxiv([paper("2611.00001"), paper("2611.00002")])
    report = run(db, resumed)
    assert statuses(report) == ["reused", "succeeded"]  # plan #2 reused, collect runs
    assert resumed.calls
    assert report.steps[1].detail["new_items"] == 1
    assert runs(db)[-1] == ("collect", 3, "succeeded")


def test_collect_older_than_a_newer_plan_is_not_reused(db):
    """The process stopped after `--rerun plan` succeeded, before collect started."""
    run(db, FakeArxiv([paper("2611.00001")]))
    with db.begin() as connection:
        connection.execute(text("""
            INSERT INTO job_runs (job, run_date, step, status, attempt, finished_at, detail)
            SELECT job, run_date, step, status, 2, now(), detail FROM job_runs
            WHERE step = 'plan' AND attempt = 1
        """))
    fake = FakeArxiv([paper("2611.00001")])
    report = run(db, fake)
    assert statuses(report) == ["reused", "succeeded"]
    assert fake.calls


def test_rerun_plan_reruns_collect_even_if_it_succeeded(db):
    run(db, FakeArxiv([]))
    fake = FakeArxiv([])
    report = run(db, fake, rerun_from="plan")
    assert statuses(report) == ["succeeded", "succeeded"]
    assert fake.calls


def test_a_failed_write_leaves_no_partial_data(db, monkeypatch):
    def broken(session, papers, source_id, seen_on):
        session.execute(text("INSERT INTO items (canonical_key, kind, title) VALUES ('x:1', 'paper', 't')"))
        raise RuntimeError("disk full")

    monkeypatch.setattr(daily, "store_papers", broken)
    report = run(db, FakeArxiv([paper("2611.00001")]))
    assert report.steps[-1].error == "RuntimeError: disk full"
    assert count(db, Item) == 0  # rolled back together with the step


def test_an_incomplete_day_fails_the_step_and_writes_nothing(db):
    """Review finding 2: a cut-short fetch must not be recorded as a finished window."""
    fake = FakeArxiv(
        [paper("2611.00001")], error=IncompleteResults("arXiv returned 400 of 950"), fail_on=3,
    )
    report = run(db, fake)
    assert statuses(report) == ["succeeded", "failed"]
    assert "IncompleteResults: arXiv returned 400 of 950" in report.steps[1].error
    assert count(db, Item) == 0
    # Nothing is reused: the next run fetches the whole window again.
    again = FakeArxiv([paper("2611.00001")])
    assert run(db, again).ok and len(again.calls) == 7


def test_a_day_over_the_limit_fails_instead_of_truncating(db):
    fake = FakeArxiv(error=RangeTooLarge("3500 papers ... exceed the limit of 3000"))
    report = run(db, fake)
    assert not report.ok
    assert report.steps[1].error.startswith("RangeTooLarge: 3500 papers")


def test_large_collections_are_written_in_batches(db, monkeypatch):
    monkeypatch.setattr(daily, "WRITE_BATCH", 3)
    papers = [paper(f"2611.{n:05d}") for n in range(1, 8)]
    report = run(db, FakeArxiv(papers))
    assert report.steps[1].detail["new_items"] == 7
    assert count(db, Item) == 7 and count(db, ItemSighting) == 7


def test_weekend_is_skipped_without_fetching(db):
    saturday = date(2026, 12, 5)
    fake = FakeArxiv(error=AssertionError("no topic, no fetch"))
    report = run(db, fake, run_date=saturday, clock=datetime(2026, 12, 5, 10, 41, tzinfo=UTC))
    assert report.ok
    assert statuses(report) == ["skipped", "skipped"]
    assert report.steps[0].detail["reason"] == "no enabled topic for ISO weekday 6"
    assert fake.calls == []


def test_an_abandoned_running_step_is_recovered(db):
    with db.begin() as connection:
        connection.execute(text("""
            INSERT INTO job_runs (job, run_date, step, status)
            VALUES ('daily', :d, 'plan', 'running')
        """), {"d": MONDAY})
    report = run(db, FakeArxiv([]))
    assert report.ok and report.recovered == 1
    assert runs(db) == [("plan", 1, "failed"), ("plan", 2, "succeeded"), ("collect", 1, "succeeded")]


def test_a_second_copy_of_the_same_day_exits(db):
    with db.connect().execution_options(isolation_level="AUTOCOMMIT") as other:
        other.execute(text("SELECT pg_advisory_lock(hashtextextended('nitobei:daily:2026-11-30', 0))"))
        with pytest.raises(AlreadyRunning):
            run(db, FakeArxiv(error=AssertionError("must not fetch")))
        other.execute(text("SELECT pg_advisory_unlock_all()"))
    assert runs(db) == []
    assert run(db, FakeArxiv([])).ok  # the lock was released


def test_each_topic_keeps_its_own_window(db):
    """Review finding 3: another topic's run must not move this topic's window."""
    thursday, thursday_run = date(2026, 12, 3), datetime(2026, 12, 3, 10, 41, tzinfo=UTC)
    run(db, FakeArxiv([]), run_date=thursday, clock=thursday_run)  # video generation
    for day in (4, 7, 8, 9):  # Friday, then Monday to Wednesday: other topics
        run(db, FakeArxiv([]), run_date=date(2026, 12, day),
            clock=datetime(2026, 12, day, 10, 41, tzinfo=UTC))

    next_thursday = datetime(2026, 12, 10, 10, 41, tzinfo=UTC)
    fake = FakeArxiv([])
    report = run(db, fake, run_date=date(2026, 12, 10), clock=next_thursday)
    assert report.steps[0].detail["topic"] == "video-generation"
    assert fake.window == (thursday_run - daily.OVERLAP, next_thursday)
    assert "gap_from" not in report.steps[0].detail


def test_same_topic_next_week_overlaps_the_previous_window(db):
    run(db, FakeArxiv([paper("2611.00001")]))
    next_monday = MONDAY_RUN + WEEK
    fake = FakeArxiv([paper("2611.00001"), paper("2612.00003", day=5, month=12)])
    report = run(db, fake, run_date=MONDAY + WEEK, clock=next_monday)

    assert fake.window == (MONDAY_RUN - daily.OVERLAP, next_monday)
    detail = report.steps[1].detail
    assert (detail["new_items"], detail["new_sightings"]) == (1, 2)  # seen again on a new day
    assert count(db, Item) == 2 and count(db, ItemSighting) == 3


def test_a_long_gap_is_capped_and_reported(db):
    run(db, FakeArxiv([]))
    later_run = datetime(2026, 12, 28, 10, 41, tzinfo=UTC)  # four weeks later, a Monday
    fake = FakeArxiv([])
    report = run(db, fake, run_date=date(2026, 12, 28), clock=later_run)
    assert fake.window == (later_run - daily.MAX_WINDOW, later_run)
    assert report.steps[0].detail["gap_from"] == (MONDAY_RUN - daily.OVERLAP).isoformat()


def test_a_past_day_ends_at_new_york_midnight(db):
    fake = FakeArxiv([])
    run(db, fake, clock=datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
    # Monday 30 November ends at 00:00 EST on 1 December = 05:00 UTC.
    assert fake.window[1] == datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


def test_collect_uses_the_frozen_plan(db):
    run(db, FakeArxiv([]))
    with db.begin() as connection:
        connection.execute(text("UPDATE topics SET keywords = '{changed}' WHERE slug = 'llm'"))
    fake = FakeArxiv([])
    run(db, fake, rerun_from="collect")
    assert "changed" not in fake.calls[0]["keywords"]

    replanned = FakeArxiv([])
    run(db, replanned, rerun_from="plan")
    assert replanned.calls[0]["keywords"] == ["changed"]


def test_unknown_rerun_step_is_rejected(db):
    with pytest.raises(ValueError, match="Unknown step 'summarise'"):
        run(db, FakeArxiv([]), rerun_from="summarise")


def test_cli_run_daily(db, monkeypatch, capsys):
    fake = FakeArxiv([paper("2611.00001")])
    monkeypatch.setattr(cli, "create_database_engine", lambda: db)
    monkeypatch.setattr(cli, "make_arxiv_client", fake)
    monkeypatch.setattr(daily, "datetime", _FrozenDatetime)

    assert cli.main(["run", "daily", "--date", "2026-11-30"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "nitobei run daily 2026-11-30 (America/New_York)"
    assert out[1].split()[:3] == ["plan", "succeeded", "#1"]
    assert "LLM (llm)" in out[1]
    assert out[2].split()[:3] == ["collect", "succeeded", "#1"]
    assert "fetched 1 over 7 day(s): 1 new, 0 updated, 1 new sightings" in out[2]

    assert cli.main(["run", "daily", "--date", "2026-11-30"]) == 0
    assert "done earlier" in capsys.readouterr().out


def test_cli_run_daily_failure_exits_1(db, monkeypatch, capsys):
    monkeypatch.setattr(cli, "create_database_engine", lambda: db)
    monkeypatch.setattr(cli, "make_arxiv_client", FakeArxiv(error=ArxivError("arXiv API error: bad")))
    assert cli.main(["run", "daily", "--date", "2026-11-30"]) == 1
    assert "ArxivError: arXiv API error: bad" in capsys.readouterr().err


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return MONDAY_RUN if tz is None else MONDAY_RUN.astimezone(tz)
