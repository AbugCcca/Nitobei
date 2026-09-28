# Day 06: Create and list documents through FastAPI

Date: 2026-09-28 (America/New_York).

## Starting state and scope

Started with a clean worktree at `2a9d603`. Reviewed the model, shared engine configuration, migration, existing tests, requirements, and Day 05 journal. Docker Desktop was not running, so the first database check failed with connection refusal. Started Desktop and the existing Compose database without deleting or replacing its volume. Confirmed revision **331194f5b744 (head)** and no pending model differences.

Added document request/response schemas, synchronous POST/GET routes, per-request sessions, and classified database error responses. No dependency, migration, model, React, CORS, import, retrieval, or AI changes were required. `/health` and `/ready` keep their existing implementations and responsibilities.

## API contracts

- `POST /documents` accepts only `title` and optional `source_url`. Unknown fields are rejected. Title is stripped and must contain at least one non-whitespace character. Omitted or null URLs are accepted; a supplied URL must pass Pydantic `HttpUrl` validation (HTTP/HTTPS only).
- Invalid requests return 422 before the route performs database work. The session dependency may be constructed, but it does not open a connection until used.
- Pydantic's URL object is explicitly converted with `str(...)` before assignment to the text column. Normalization may add a trailing slash or normalize the hostname. Validation checks URL syntax, not reachability or content; the application does not fetch the URL.
- Successful POST returns 201 with exactly `id`, `title`, `source_url`, and `created_at`. The ID and timestamp are database-generated.
- `GET /documents` returns 200 and a list ordered by `id ASC`; an empty table returns `[]`. There is no pagination or result-size limit in this stage.

Example request:

```json
{
  "title": "  FastAPI documentation  ",
  "source_url": "https://fastapi.tiangolo.com/"
}
```

The stored title is `FastAPI documentation`. Response timestamps serialize as ISO 8601 values with a time-zone offset (UTC responses use `Z`). The response URL is text, matching the existing database column; the input uses the stricter URL type.

## Session and transaction lifecycle

`get_session` creates a new synchronous `Session` for each request, bound to the existing lifespan-owned Engine. It never shares a global Session. Its `with` block closes the session and releases checked-out connections. On an exception it explicitly rolls back and re-raises; it does not reinterpret every error as availability failure. A read-only request's implicit transaction is closed without committing writes.

POST flow:

1. Pydantic validates input and trims the title.
2. Create a `Document`, convert the URL to text, and call `session.add()` to stage it.
3. `session.flush()` sends the INSERT inside the transaction. PostgreSQL RETURNING supplies the generated ID and timestamp. Flush is not a durable commit.
4. `DocumentResponse.model_validate(document)` reads attributes using `from_attributes=True`, producing a response object while the transaction is still open. Serialization validation failures can therefore still trigger rollback.
5. `session.commit()` commits the transaction. Return 201 only if this succeeds; FastAPI serializes the response model to JSON.
6. The dependency closes the session at request completion.

`refresh()` would issue another SELECT to reload an object's attributes. It is unnecessary here because flush/RETURNING already provides both generated fields. Constructing the response before commit avoids a post-commit attribute reload caused by SQLAlchemy's default expiration behavior. GET uses `select(Document).order_by(Document.id)` and converts rows to response models before closing its session.

## Error classification and limitations

Connection invalidation, driver connection failures without a server SQLSTATE, PostgreSQL connection-class SQLSTATEs, server shutdown/startup, exhausted server connections, connection authentication/configuration failures, and pool checkout timeout return generic **503** with `{"detail":"Database unavailable"}`.

Other DBAPI errors return a generic **500** and an English application warning/error without SQL, connection URL, or exception details. Missing tables, constraint violations, and query cancellation are not disguised as 503. Unrelated Python errors remain ordinary server errors. `/ready` retains its previous broader readiness-check error handling.

No automatic POST retry is implemented. A network failure during COMMIT can leave the client uncertain whether the database committed; rollback cannot undo a commit already accepted by the server. Future retry/idempotency design must account for this. The known stopped-database experiment failed before insertion and verified no additional row appeared.

CORS still allows only the existing GET methods/origins. Swagger on the API origin works without widening cross-origin permissions; React POST integration is future work. No authentication, pagination, duplicate prevention, or edit/delete endpoints are added.

## Automated tests

```bash
.venv/bin/python -m pytest -q
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest -q
.venv/bin/python -m pip check
```

- Default run: **26 passed, 10 skipped**.
- Opt-in real PostgreSQL run: **36 passed**.
- Dependency check: no broken requirements. The two existing Starlette/httpx/AnyIO deprecation warnings remain.
- Moved the existing disposable-database fixture and migration helper into `backend/tests/conftest.py` for reuse; retained the migration round-trip test. Tests create random databases and only remove the databases they created. No development records are deleted or truncated.
- Real PostgreSQL tests cover empty lists, creation, trimming, generated fields, ascending order, nullable/omitted URLs, HTTP/HTTPS URLs, normalized text storage, and persistence visible from a separate connection.
- Missing, null, or whitespace-only titles; invalid/FTP/hostless/empty URLs; and extra request fields produce 422 with zero inserted rows in each isolated database.
- Simulated session failures cover unavailable connections, pool exhaustion, programming/constraint errors, query cancellation, unrelated Python errors, rollback/close behavior, and commit failures never returning 201. These classification tests are mocks, separate from the real outage experiment below.

## Actual HTTP requests and API restart

Started Uvicorn on `127.0.0.1:8000` with PID **3474**. Actual HTTP GET found zero development records; actual POST returned **201**, creating the retained demonstration row:

- ID: **3**
- Title: `Nitobei demo: FastAPI documentation (HTTP verification)`
- Source: `https://fastapi.tiangolo.com/`
- Created at: `2026-09-28T15:31:44.156749Z`

GET returned that row. Stopped this API process gracefully and started a new process, PID **3490**. GET again returned ID 3, confirming persistence across an API restart. The ID does not start at 1 because earlier rolled-back verification inserts consumed identity sequence values. No existing records were removed.

## Actual database outage and recovery

Used `docker compose stop --timeout 10 db`, then tested against the running API process:

| Request | Database stopped | Measured time |
| --- | --- | --- |
| GET /health | 200 | 0.002 s |
| GET /ready | 503 | 0.002 s |
| GET /documents | 503, generic body | 0.001 s |
| POST /documents | 503, generic body | 0.002 s |

The experiment restored PostgreSQL in a `finally` block using `docker compose up -d --wait --wait-timeout 90 db`. Without restarting PID 3490, `/ready` returned 200 in 0.008 s and GET `/documents` returned 200 in 0.005 s. The full list matched the pre-outage list; the failed POST inserted no record. PostgreSQL remained healthy on `127.0.0.1:5432`.

## Browser /docs verification

Separately used the Codex in-app browser at `http://127.0.0.1:8000/docs` and operated Swagger's Try it out / Execute controls:

- GET `/documents`: actual Server response **200**, showing demonstration ID 3.
- POST `/documents` with `{"title":"   ","source_url":null}`: actual Server response **422**, with `Title must not be blank`.

The browser checks were performed by the agent, not manually by the user. The successful POST 201 and restart/outage checks above were performed by an HTTP script, not through Swagger. No extra demonstration row was created in the browser.

## Final state

Development database retains demonstration ID 3 for the next frontend stage. PostgreSQL and the local API process (PID 3490, port 8000, no reload mode) are left running; the Swagger tab is retained. No frontend server was started. This stage stops at create/list APIs.

## Reference

- [SQLAlchemy Session basics, transactions, and expiration](https://docs.sqlalchemy.org/en/20/orm/session_basics.html)
