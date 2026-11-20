"""Command-line entry point: `nitobei <command>`.

Pipeline commands such as `nitobei run daily` are added here as they are built,
so systemd timers can call the same code the API uses.
"""

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from nitobei import __version__
from nitobei.database import create_database_engine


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nitobei", description="Nitobei command-line tools")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    check = commands.add_parser("db-check", help="check that PostgreSQL is reachable")
    check.set_defaults(handler=db_check)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
