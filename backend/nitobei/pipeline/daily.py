"""`nitobei run daily`: the morning collection job.

Steps so far: plan -> collect. Later steps (summarise, outbox event) are appended
to `daily_steps` and inherit resume-from-failure from the runner.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, func, literal_column, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from nitobei.collect.arxiv import ArxivClient, ArxivPaper
from nitobei.models import Item, ItemSighting, JobRun, Source, Topic
from nitobei.pipeline.runner import JobReport, Step, StepContext, StepReport, StepResult, run_job

JOB = "daily"
LOCAL_TZ = ZoneInfo("America/New_York")
# arXiv shows a paper only once it is announced, up to ~3.5 days after submission
# (Thursday afternoon -> Sunday evening). Each window starts this far before the
# same topic's previous window ended; papers seen twice are stored once.
OVERLAP = timedelta(days=3)
# Each topic comes round once a week, so its windows are about a week long.
FIRST_WINDOW = timedelta(days=7)
MAX_WINDOW = timedelta(days=7) + OVERLAP
# The window is fetched one day at a time, each day completely. A day with more
# papers than this fails the step instead of being cut short.
SEGMENT = timedelta(days=1)
MAX_PAPERS_PER_SEGMENT = 3000
# Rows per INSERT: stays well below PostgreSQL's 65,535 bind parameters.
WRITE_BATCH = 1000

Clock = Callable[[], datetime]
ArxivFactory = Callable[[], ArxivClient]


def today(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(LOCAL_TZ).date()


def _end_of_day(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, LOCAL_TZ).astimezone(UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _previous_until(session: Session, run_date: date, topic: str) -> datetime | None:
    """Where this topic's last successful collect before this day stopped.

    Progress is kept per topic: a run of another topic must not move this
    topic's window forward, or the days in between would never be collected.
    """
    detail = session.scalar(
        select(JobRun.detail)
        .where(
            JobRun.job == JOB, JobRun.step == "collect", JobRun.status == "succeeded",
            JobRun.run_date < run_date, JobRun.detail["topic"].astext == topic,
        )
        .order_by(JobRun.run_date.desc(), JobRun.id.desc())
        .limit(1)
    )
    if not detail or "until" not in detail:
        return None
    return datetime.fromisoformat(detail["until"])


def segments(since: datetime, until: datetime) -> Iterator[tuple[datetime, datetime]]:
    start = since
    while start < until:
        end = min(start + SEGMENT, until)
        yield start, end
        start = end


def make_plan(clock: Clock) -> Callable[[StepContext, Session], StepResult]:
    def plan(context: StepContext, session: Session) -> StepResult:
        weekday = context.run_date.isoweekday()
        topic = session.scalar(select(Topic).where(Topic.weekday == weekday, Topic.enabled))
        if topic is None:
            return StepResult({"reason": f"no enabled topic for ISO weekday {weekday}"}, skipped=True)
        if not topic.arxiv_categories:
            raise ValueError(f"Topic {topic.slug} has no arXiv categories")

        # Today: up to now. A past day: up to the end of that day in New York.
        until = min(clock(), _end_of_day(context.run_date))
        previous = _previous_until(session, context.run_date, topic.slug)
        since = (previous - OVERLAP) if previous is not None else until - FIRST_WINDOW
        # A topic left out for weeks would otherwise ask for a month at once;
        # `gap_from` records where the uncollected stretch began.
        capped = since < until - MAX_WINDOW
        if capped:
            since = until - MAX_WINDOW
        if since >= until:
            raise ValueError(f"Empty collection window {since} .. {until}")
        detail = {
            "topic_id": topic.id,
            "topic": topic.slug,
            "name": topic.name,
            "arxiv_categories": list(topic.arxiv_categories),
            "keywords": list(topic.keywords),
            "since": _iso(since),
            "until": _iso(until),
            "max_papers_per_segment": MAX_PAPERS_PER_SEGMENT,
        }
        if capped:
            detail["gap_from"] = _iso(previous - OVERLAP)
        # Frozen here so a re-run collects exactly what was planned, even if the
        # topic is edited in between.
        return StepResult(detail)

    return plan


def make_collect(arxiv_factory: ArxivFactory) -> Callable[[StepContext, Session], StepResult]:
    def collect(context: StepContext, session: Session) -> StepResult:
        plan = context.outputs["plan"]
        if "topic" not in plan:
            return StepResult({"reason": "no topic planned"}, skipped=True)
        since = datetime.fromisoformat(plan["since"])
        until = datetime.fromisoformat(plan["until"])

        # Network first: the database transaction starts only when writing. Any
        # incomplete day raises, so nothing is written and the step can be re-run.
        papers: list[ArxivPaper] = []
        days = []
        client = arxiv_factory()
        try:
            for start, end in segments(since, until):
                result = client.fetch_range(
                    plan["arxiv_categories"], start, end,
                    keywords=plan["keywords"], max_papers=plan["max_papers_per_segment"],
                )
                papers.extend(result.papers)
                days.append({"since": _iso(start), "until": _iso(end), "total": result.total})
        finally:
            client.close()

        source = session.scalar(select(Source).where(Source.kind == "arxiv", Source.enabled))
        if source is None:
            raise LookupError("No enabled arXiv source in the sources table")
        counts = store_papers(session, papers, source.id, context.run_date)
        session.execute(
            update(Source).where(Source.id == source.id).values(last_fetched_at=func.now())
        )
        return StepResult({
            "topic": plan["topic"],
            "since": plan["since"],
            "until": plan["until"],
            "segments": days,
            "fetched": counts.pop("papers"),
            **counts,
        })

    return collect


def store_papers(
    session: Session, papers: list[ArxivPaper], source_id: int, seen_on: date
) -> dict[str, int]:
    """Upsert items and record today's sightings; safe to repeat."""
    # One row per paper: ON CONFLICT cannot touch the same row twice in one statement.
    unique = list({paper.canonical_key: paper for paper in papers}.values())
    counts = {"papers": len(unique), "new_items": 0, "updated_items": 0, "new_sightings": 0}
    for first in range(0, len(unique), WRITE_BATCH):
        batch = _store_batch(session, unique[first:first + WRITE_BATCH], source_id, seen_on)
        for name, value in batch.items():
            counts[name] += value
    return counts


def _store_batch(
    session: Session, papers: list[ArxivPaper], source_id: int, seen_on: date
) -> dict[str, int]:
    rows = [
        {
            "canonical_key": paper.canonical_key,
            "kind": "paper",
            "arxiv_id": paper.arxiv_id,
            "title": paper.title,
            "authors": list(paper.authors),
            "categories": list(paper.categories),
            "abstract": paper.abstract,
            "url": paper.abs_url,
            "pdf_url": paper.pdf_url,
            "published_at": paper.published,
        }
        for paper in papers
    ]
    statement = insert(Item).values(rows)
    changing = ("title", "authors", "categories", "abstract", "url", "pdf_url", "published_at")
    statement = statement.on_conflict_do_update(
        index_elements=[Item.canonical_key],
        set_={name: statement.excluded[name] for name in changing} | {"updated_at": func.now()},
        # Only touch rows whose metadata changed (e.g. a new version's abstract).
        where=tuple_(*(getattr(Item, name) for name in changing)).is_distinct_from(
            tuple_(*(statement.excluded[name] for name in changing))
        ),
    ).returning(
        Item.canonical_key,
        # PostgreSQL idiom: xmax is 0 for a freshly inserted row, non-zero after an update.
        literal_column("(xmax = 0)").label("inserted"),
    )
    written = session.execute(statement).all()
    new_items = sum(1 for row in written if row.inserted)

    url_by_key = {row["canonical_key"]: row["url"] for row in rows}
    ids = session.execute(
        select(Item.id, Item.canonical_key).where(Item.canonical_key.in_(url_by_key))
    ).all()
    sightings = insert(ItemSighting).values([
        {"item_id": item_id, "source_id": source_id, "seen_on": seen_on,
         "source_url": url_by_key[key]}
        for item_id, key in ids
    ]).on_conflict_do_nothing(
        index_elements=[ItemSighting.item_id, ItemSighting.source_id, ItemSighting.seen_on]
    ).returning(ItemSighting.id)
    new_sightings = len(session.execute(sightings).all())
    return {
        "new_items": new_items,
        "updated_items": len(written) - new_items,
        "new_sightings": new_sightings,
    }


def daily_steps(arxiv_factory: ArxivFactory, clock: Clock) -> list[Step]:
    return [
        Step("plan", make_plan(clock)),
        Step("collect", make_collect(arxiv_factory)),
    ]


def run_daily(
    engine: Engine,
    run_date: date,
    arxiv_factory: ArxivFactory,
    *,
    rerun_from: str | None = None,
    clock: Clock = lambda: datetime.now(UTC),
    on_step: Callable[[StepReport], None] = lambda _: None,
) -> JobReport:
    return run_job(
        engine, JOB, run_date, daily_steps(arxiv_factory, clock),
        rerun_from=rerun_from, on_step=on_step,
    )
