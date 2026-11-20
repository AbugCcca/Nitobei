"""Shared synchronous PostgreSQL engine configuration."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL, Engine, create_engine

# backend/nitobei/database.py -> repository root
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def database_url() -> URL:
    # Process environment wins; keep password characters literal.
    load_dotenv(ENV_FILE, override=False, interpolate=False)
    for name in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        if not os.environ.get(name):
            raise ValueError(f"Set {name} in the environment or project .env")

    try:
        port = int(os.environ.get("POSTGRES_PORT", "5432"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("POSTGRES_PORT must be an integer from 1 to 65535") from None

    return URL.create(
        "postgresql+psycopg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        port=port,
        database=os.environ["POSTGRES_DB"],
    )


def create_database_engine() -> Engine:
    # Creating the engine is lazy: startup does not require a live database.
    return create_engine(
        database_url(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=0,
        pool_timeout=3,
        connect_args={
            "connect_timeout": 3,
            "options": "-c statement_timeout=3000",
        },
        hide_parameters=True,
    )
