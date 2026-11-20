"""Command-line entry point: `nitobei <command>`.

Pipeline commands such as `nitobei run daily` are added here as they are built,
so systemd timers can call the same code the API uses.
"""

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from nitobei import __version__
from nitobei.database import create_database_engine
from nitobei.models import Topic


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nitobei", description="Nitobei command-line tools")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    check = commands.add_parser("db-check", help="check that PostgreSQL is reachable")
    check.set_defaults(handler=db_check)

    topic_list = commands.add_parser("topics", help="list the weekday collection topics")
    topic_list.set_defaults(handler=topics)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
