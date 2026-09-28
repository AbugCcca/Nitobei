# Day 08 — Synchronous UTF-8 text import

## Starting state and design

Inspected the clean Git checkout, Day 07, models, migrations, API schemas and handlers, pinned requirements, tests, and live processes. PostgreSQL was healthy at revision `331194f5b744`. Verified the live API listener and its command before stopping it to load the new route; did not act on an unverified historical PID. React remains unchanged.

`POST /documents/import` accepts multipart/form-data with required `file` and `title` fields. Multipart separates named parts in one HTTP request: the title is a form field, while the file part contains bytes and filename metadata. The response is the existing four-field document metadata schema with status 201. Source URL is null. Existing JSON POST and GET contracts remain unchanged; neither returns content.

Flow: parse multipart → validate title → read at most 1,048,577 bytes → check size → strictly decode UTF-8 → validate text → add document to the request Session → flush → construct metadata response → commit → return 201. Request cleanup closes the Session; exceptions trigger rollback. The Session object can exist during validation, but validation does not acquire a database connection or start a write transaction. Flush issues INSERT and gets database-generated ID/time; commit makes the transaction durable. No refresh is needed.

Small files are processed synchronously in the existing synchronous endpoint/thread-pool architecture. This keeps resource use and failure handling understandable without introducing job queues or asynchronous database access. Large or expensive imports will need a separate design.

## Schema and dependency

Added `python-multipart==0.0.32` to the existing pinned requirements file. Added nullable SQLAlchemy Text `Document.content`, deferred so ordinary metadata list queries do not load the body.

Generated and manually reviewed `65e8857bcc52_add_nullable_document_content.py`: upgrade only adds nullable `documents.content`; downgrade only drops it. Existing rows retain null content, with no fabricated backfill. Downgrade permanently destroys imported content and must not be used casually on development data. No development downgrade was performed. The existing round-trip migration test runs only in its newly created disposable database.

```bash
.venv/bin/python -m pip install python-multipart
.venv/bin/alembic revision --autogenerate -m "add nullable document content"
.venv/bin/alembic upgrade head
.venv/bin/alembic current
.venv/bin/alembic check
```

Development revision is now `65e8857bcc52 (head)`; Alembic check reports no new upgrade operations.

## Validation and resource boundaries

- Title uses the existing DocumentCreate stripping/nonblank validator.
- Case-insensitive `.txt` suffix required; unsupported extension returns 415. The filename is never used to construct a path. MIME type is not used as evidence of valid content.
- Content limit is 1 MiB (1,048,576 bytes), including a BOM if present. Read only limit + 1 bytes and return 413 if exceeded; client size declarations are not trusted.
- Bytes and characters differ: a UTF-8 character can occupy multiple bytes. Boundary tests use multibyte text, not just ASCII character counts.
- Strict `utf-8-sig` decoding accepts UTF-8 with or without BOM and removes only the leading encoding marker. Invalid UTF-8, empty/BOM-only content, whitespace-only content, and NUL return 422. Checking `strip()` does not replace stored content: spaces, tabs, CRLF, and other newlines remain intact.
- The upload stream closes in a finally block for reading/validation failures and success; invalid titles explicitly close it. FastAPI also owns parsed-form cleanup, including framework validation failures. The application never saves the upload as a local file. Starlette's multipart parser may spool uploads to temporary storage before the route runs; that is distinct from persisting a user-named file.
- Existing database error classification returns generic 503 for unavailable connections and generic 500 for other database errors; programming failures are not reclassified as outages. Responses contain no SQL or connection details.

The OpenAPI description explicitly states that the 1 MiB cap applies to file content, not the entire multipart body. This is not production-grade request limiting or complete upload protection. Multipart parsing precedes this route's bounded read; total body, concurrency, authentication, rate limits, and deployment-level protections remain future work.

## Automated checks

```bash
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest -q
.venv/bin/python -m pip check
```

**59 tests passed**, including all existing backend tests; pip check found no broken requirements. Two existing Starlette/httpx/AnyIO deprecation warnings remain.

Real isolated PostgreSQL tests verify exact text persistence (BOM, Unicode, tabs, spaces, CRLF), nullable source, unchanged metadata contracts, old-row migration compatibility, invalid title/content/encoding/NUL/extension rejection with zero inserted rows, and successful byte sizes 1 MiB - 1 and exactly 1 MiB, with 1 MiB + 1 rejected. Existing migration structure expectations now include the nullable text column.

Simulated tests separately verify bounded read size, closing accepted/rejected streams, import error classification, rollback/session cleanup, and commit failure never returning 201. These mocks are not presented as real outages. Test databases are independently generated; development records are never truncated or deleted.

## Actual HTTP upload and recoverable outage

Wrote a 345-byte UTF-8 technical note about transaction boundaries, whitespace preservation, bounded reads, and manual retry, with a multilingual line. This locally authored HTTP test fixture is not an upload saved by the application.

Before the experiment GET `/documents` returned only ID 3. Stopped PostgreSQL using `docker compose stop --timeout 10 db`. A single real multipart POST returned **503**, `{"detail":"Database unavailable"}`, in **0.016 seconds**; `/health` remained 200. A finally block restored PostgreSQL using `docker compose up -d --wait --wait-timeout 90 db`. There was no automatic POST retry.

After `/ready` recovered to 200, GET still returned only ID 3, proving that the failed import inserted no record. Then explicitly submitted the same note again in a separate HTTP action: **201**, retained demonstration ID **4**, title `Nitobei import demo: bounded UTF-8 transactions`.

Direct SQL comparison verified ID 4 content exactly equals the original decoded 345-byte note. ID 3 still exists with null content; the database contains exactly the two records. GET returns metadata for IDs `[3, 4]` without content. No browser or Swagger manual verification is claimed; these were real HTTP script requests and SQL checks.

A connection loss during COMMIT can still leave a client uncertain whether a transaction committed. Transactions prevent a partial title/body row, but do not provide exactly-once delivery. Inspect state before manually retrying; idempotency is not implemented.

## Final state and limits

PostgreSQL is healthy on `127.0.0.1:5432`, retaining its existing volume. API PID **2440** listens on `127.0.0.1:8000`; the same process survived the database outage and recovery. Existing Vite PID **1821** remains on `127.0.0.1:5173` without frontend changes.

No content retrieval endpoint, frontend form, background tasks, PDF/OCR, crawler, or AI features were added. Import is synchronous and limited to small UTF-8 text; filename/MIME checks cannot establish that arbitrary text is trustworthy. Content is stored as data only.

Reviewed staged differences and checked for environment credentials and generated artifacts before a local commit. No push is performed.
