# Day 04: Connect FastAPI to PostgreSQL and add readiness

Date: 2026-09-27 (America/New_York).

## Starting state and scope

- The `main` worktree was clean at `a7ac169`.
- Reviewed `backend/main.py`, `backend/requirements.txt`, `compose.yaml`, `.env.example`, and `docs/day-03.md` before editing.
- PostgreSQL was healthy on `127.0.0.1:5432`. No existing API was listening on port 8000.
- The project uses `.venv` and a pinned pip requirements file; this workflow remains unchanged.
- Added synchronous database connectivity and `GET /ready`. The existing `GET /health` response and CORS settings remain unchanged.
- No Alembic, tables, migrations, ORM models, sessions, or React changes were introduced. New code, comments, tests, and this journal are in English; existing journals remain intact.

## Dependencies and design choices

Installed SQLAlchemy **2.0.54** and psycopg **3.3.6**, including its binary package. SQLAlchemy manages the connection pool; a separate psycopg pool is unnecessary. The binary distribution provides the driver without requiring a local PostgreSQL client-library build.

Installed pytest **9.1.1** and httpx **0.28.1** for isolated HTTP/configuration tests. Recorded the installed packages and their dependencies with `pip freeze` in the existing `backend/requirements.txt`; previous package versions were retained. Alembic is deferred to the table/migration stage.

The initial pip attempt could not resolve PyPI inside the sandbox. The same installation succeeded after a formal permission request, inside the project virtual environment. `pip check` passed.

The existing routes are synchronous, so `def ready(...)` uses SQLAlchemy's synchronous interface and psycopg's synchronous driver. FastAPI runs synchronous route handlers in its worker thread pool. The `asynccontextmanager` in `main.py` is FastAPI's startup/shutdown lifecycle mechanism; it does not introduce asynchronous database access.

## Configuration and credential handling

`backend/database.py` reads the project-root `.env` by an absolute path derived from `__file__`, so loading does not depend on the shell's current directory. Explicit process environment variables take precedence. Dotenv interpolation is disabled to preserve literal password text such as `${...}`.

Required variables: `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD`. Optional client connection settings: `POSTGRES_HOST` (default `127.0.0.1`) and `POSTGRES_PORT` (default `5432`). The latter two configure FastAPI's destination; they do not change Compose's fixed port binding.

Missing/empty credentials or an invalid port produce a configuration error without including supplied values. Configuration errors prevent API startup; an unavailable database with valid configuration does not. The engine is created lazily and opens its first actual connection when a request needs one.

The URL is built with `URL.create("postgresql+psycopg", ...)`, passing each raw field separately. This avoids parsing a concatenated URL and preserves password characters such as `@`, `/`, `:`, `%`, and `#`. Do not pre-encode the password. For `.env` values containing dollar signs or spaces, use single quotes as indicated in `.env.example`.

The real `.env` was not changed or printed. The example retains credential placeholders and adds non-secret host/port defaults. As before, editing the local password does not rotate a password already initialized in the PostgreSQL volume.

## Engine, pool, connection, and lifecycle

- **Engine:** one shared SQLAlchemy object per FastAPI application lifespan/process. It holds the PostgreSQL driver configuration and a connection pool; it is not a single open connection.
- **Pool:** a collection of reusable database connections. This configuration allows up to five connections per process, no overflow, and waits up to three seconds for an available connection.
- **Connection:** one checked-out connection used by a request. `with engine.connect() as connection` returns it to the pool even when query execution raises an exception. The context also rolls back the implicit read transaction before returning the connection.
- **Recovery:** `pool_pre_ping=True` checks a pooled connection before reuse and replaces stale connections when possible. A failed request receives 503; a later request can establish a new connection after PostgreSQL returns.
- **Shutdown:** the lifespan's `finally` block calls `engine.dispose()` to close pooled connections.

Psycopg's connection establishment timeout is three seconds. PostgreSQL's `statement_timeout` is 3000 milliseconds for connections from this engine. These limit separate phases, not the complete HTTP request. They are not a universal deadline for every DNS or network-blackhole failure; the stopped-local-database scenario was measured separately below.

## Endpoint behavior and data flow

`GET /health` returns HTTP 200 with `{"status":"ok","service":"nitobei"}` without accessing the database.

`GET /ready` borrows a connection and executes `text("SELECT 1")`. `text()` marks a literal SQL statement for SQLAlchemy; `scalar_one()` reads its single result. Success returns HTTP 200 with `{"status":"ok","database":"ok"}`. SQLAlchemy connection, query, or pool errors return HTTP 503 with `{"status":"unavailable","database":"unavailable"}`.

The failure log contains only `Database readiness check failed`. Neither the response nor the application warning includes an exception, password, host, or connection URL. SQL echo is not enabled, and SQLAlchemy parameter hiding is enabled as an additional precaution.

Request flow: HTTP request -> FastAPI worker thread -> shared engine -> pool checkout/pre-ping -> psycopg/PostgreSQL -> `SELECT 1` result -> connection returned -> sanitized HTTP response.

`SELECT 1` demonstrates that the configured database can accept this connection and execute a simple query at that moment. A reused pooled connection does not revalidate a recently changed password. The query does not validate schema migrations, a `documents` table, write permissions, storage capacity, application queries, or future availability.

## Automated tests: isolated, no PostgreSQL required

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
```

Result: **13 tests passed**, and no broken requirements were found.

- HTTP tests replace engine creation with a mock. They cover unchanged liveness without a database call, successful readiness, connection/query failures, pool timeout, sanitized responses/logs, connection release, shutdown disposal, and recovery within one application lifespan.
- Configuration tests use synthetic credentials and temporary dotenv files. They verify special password characters reach the driver's connection arguments unchanged, literal dotenv values, process-variable precedence, required configuration, and port validation. They never open a database connection.
- Pytest emitted two dependency deprecation warnings: Starlette's current TestClient prefers `httpx2`, and its `anyio.abc.BlockingPortal` alias is deprecated. Tests pass with the pinned versions; warnings were not suppressed and no unrelated framework upgrade was made.

These tests verify controlled behavior, not the real Docker/network/database path.

## Real database verification and reversible outage

Started a temporary Uvicorn process using the normal `main:app --app-dir backend` entry point on `127.0.0.1:8000`. It loaded the actual ignored `.env` and connected through the host's published PostgreSQL port. Repeated readiness once to exercise pooled reuse, stopped PostgreSQL, checked both endpoints, then restored the database. The API process remained alive with **PID 8639 throughout**.

| Database state | Endpoint | Status | Measured time |
| --- | --- | --- | --- |
| Running | `/health` | 200 | 0.001 s |
| Running, first query | `/ready` | 200 | 0.019 s |
| Running, pooled reuse | `/ready` | 200 | 0.002 s |
| Stopped | `/health` | 200 | 0.001 s |
| Stopped | `/ready` | 503 | 0.001 s |
| Restored, same API process | `/ready` | 200 | 0.014 s |
| Restored | `/health` | 200 | 0.001 s |

The outage used `docker compose stop --timeout 10 db`. Recovery used `docker compose up -d --wait --wait-timeout 90 db`. The validation harness imposed a 10-second HTTP timeout and required the outage readiness response within eight seconds; it also included a `finally` recovery path if verification failed. No volumes or data were removed.

After recovery, Compose reported `nitobei-db-1` healthy on `127.0.0.1:5432`. The harness then shut down only its own temporary API process. The database remains running. The captured API logs were checked against the actual local password without printing either the password or raw logs; no password was found.

## Running the backend

```bash
.venv/bin/python -m pip install -r backend/requirements.txt
docker compose up -d --wait --wait-timeout 90 db
.venv/bin/python -m uvicorn main:app --app-dir backend --reload
```

Inspect `http://127.0.0.1:8000/health`, `http://127.0.0.1:8000/ready`, or the API documentation at `/docs`. The existing frontend still uses `/health`.

This stage ends with database connectivity and readiness. Table definitions and Alembic migrations remain separate future work.

## References

- [SQLAlchemy 2.0 engine configuration and URL objects](https://docs.sqlalchemy.org/en/20/core/engines.html)
- [SQLAlchemy pooling and disconnect handling](https://docs.sqlalchemy.org/en/20/core/pooling.html)
- [Psycopg 3 installation](https://www.psycopg.org/psycopg3/docs/basic/install.html)
