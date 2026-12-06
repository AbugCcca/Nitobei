"""Command-line entry point: `nitobei <command>`.

Pipeline commands such as `nitobei run daily` are added here as they are built,
so systemd timers can call the same code the API uses.
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from nitobei import __version__
from nitobei.collect.arxiv import ArxivClient, ArxivError
from nitobei.collect.http import FetchError, PoliteClient
from nitobei.database import create_database_engine
from nitobei.models import Topic
from nitobei.pipeline import daily
from nitobei.pipeline.runner import AlreadyRunning, StepReport


def db_check(_: argparse.Namespace) -> int:
    """Exit 0 when PostgreSQL answers, 1 otherwise (never prints settings)."""
    try:
        engine = create_database_engine()
    except ValueError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 1
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError:
        print("Database unavailable", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print("Database ok")
    return 0


WEEKDAYS = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}


def topics(_: argparse.Namespace) -> int:
    """Print the weekday topics, the plan step of `nitobei run daily` reads."""
    engine = create_database_engine()
    try:
        with Session(engine) as session:
            rows = session.scalars(
                select(Topic).order_by(Topic.weekday.nulls_last(), Topic.slug)
            ).all()
    except SQLAlchemyError:
        print("Database unavailable", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    for topic in rows:
        day = WEEKDAYS.get(topic.weekday, "-")
        state = "" if topic.enabled else "  (disabled)"
        categories = ", ".join(topic.arxiv_categories) or "-"
        print(f"{day}  {topic.slug:<17} {topic.name}  [{categories}]{state}")
    return 0


def make_arxiv_client() -> ArxivClient:
    return ArxivClient(PoliteClient())


def arxiv_preview(args: argparse.Namespace) -> int:
    """Print recent arXiv papers for one topic. Read-only: nothing is saved."""
    engine = create_database_engine()
    try:
        with Session(engine) as session:
            topic = session.scalar(select(Topic).where(Topic.slug == args.topic))
    except SQLAlchemyError:
        print("Database unavailable", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    if topic is None:
        print(f"Unknown topic: {args.topic} (see `nitobei topics`)", file=sys.stderr)
        return 1
    if not topic.arxiv_categories:
        print(f"Topic {topic.slug} has no arXiv categories", file=sys.stderr)
        return 1

    since = datetime.now(UTC) - timedelta(days=args.days)
    keywords = topic.keywords if args.keywords else ()
    client = make_arxiv_client()
    try:
        papers = client.recent(topic.arxiv_categories, since, keywords=keywords, limit=args.limit)
    except (ArxivError, FetchError) as error:
        print(f"arXiv request failed: {error}", file=sys.stderr)
        return 1
    finally:
        client.close()

    print(f"{topic.name}: {len(papers)} papers submitted since {since:%Y-%m-%d %H:%M} UTC")
    for paper in papers:
        print(f"{paper.arxiv_id:<12} {paper.published:%m-%d}  {paper.primary_category or '-':<8} {paper.title}")
    return 0


def _describe(report: StepReport) -> str:
    detail = report.detail
    if report.status == "failed":
        return report.error or "failed"
    if "reason" in detail:
        return detail["reason"]
    if report.step == "plan":
        line = f"{detail['name']} ({detail['topic']}), {detail['since'][:16]} .. {detail['until'][:16]} UTC"
        if "gap_from" in detail:
            line += f"  (not collected: {detail['gap_from'][:16]} .. {detail['since'][:16]})"
        return line
    if report.step == "collect":
        # Collects recorded before Day 12's per-day paging have no `segments`.
        days = f" over {len(detail['segments'])} day(s)" if "segments" in detail else ""
        return (
            f"fetched {detail['fetched']}{days}: "
            f"{detail['new_items']} new, {detail['updated_items']} updated, "
            f"{detail['new_sightings']} new sightings"
        )
    return ""


def print_step(report: StepReport) -> None:
    status = "done earlier" if report.status == "reused" else report.status
    attempt = f"#{report.attempt}" if report.attempt else ""
    stream = sys.stderr if report.status == "failed" else sys.stdout
    print(f"{report.step:<8} {status:<12} {attempt:<4} {_describe(report)}", file=stream)


def run_daily(args: argparse.Namespace) -> int:
    """Run the daily job; finished steps are skipped, so a re-run resumes."""
    run_date = args.date or daily.today()
    try:
        engine = create_database_engine()
    except ValueError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 1
    print(f"nitobei run daily {run_date} (America/New_York)")
    try:
        report = daily.run_daily(
            engine, run_date, make_arxiv_client, rerun_from=args.rerun, on_step=print_step
        )
    except AlreadyRunning as error:
        print(str(error), file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print("Database unavailable", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    if report.recovered:
        print(f"Marked {report.recovered} abandoned step(s) from an earlier run as failed")
    return 0 if report.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nitobei", description="Nitobei command-line tools")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    check = commands.add_parser("db-check", help="check that PostgreSQL is reachable")
    check.set_defaults(handler=db_check)

    topic_list = commands.add_parser("topics", help="list the weekday collection topics")
    topic_list.set_defaults(handler=topics)

    preview = commands.add_parser(
        "arxiv-preview", help="print recent arXiv papers for a topic (read-only, uses the network)"
    )
    preview.add_argument("topic", help="topic slug, e.g. llm")
    preview.add_argument("--days", type=int, default=2, help="look back this many days (default 2)")
    preview.add_argument("--limit", type=int, default=20, help="at most this many papers (default 20)")
    preview.add_argument(
        "--keywords", action="store_true", help="also require one of the topic's keywords"
    )
    preview.set_defaults(handler=arxiv_preview)

    run = commands.add_parser("run", help="run a scheduled pipeline job")
    jobs = run.add_subparsers(dest="job", required=True, metavar="<job>")
    daily_job = jobs.add_parser(
        "daily", help="plan and collect today's topic (re-running resumes after a failure)"
    )
    daily_job.add_argument(
        "--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
        help="run for this day instead of today in New York",
    )
    daily_job.add_argument(
        "--rerun", choices=["plan", "collect"], metavar="STEP",
        help="run this step and every later one again (plan, collect)",
    )
    daily_job.set_defaults(handler=run_daily)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
