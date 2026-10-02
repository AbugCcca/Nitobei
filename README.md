# Nitobei

A technical knowledge assistant in development, working toward evidence-linked answers and measurable retrieval quality.

I used ChatGPT and Codex to help develop this project.

**Current milestone:** a local full-stack document workflow built with FastAPI, PostgreSQL, and React. Import a small text file through the API, browse documents in the web UI, and read their original content.

Search, generated answers, evidence citations, and AI evaluation are planned features, not implemented capabilities.

## What works today

- Create document metadata with a validated title and optional HTTP/HTTPS source URL.
- Import UTF-8 `.txt` files through the API, up to 1 MiB (1,048,576 bytes), with optional UTF-8 BOM support.
- Preserve imported text whitespace and line breaks; reject invalid encoding, blank content, and NUL characters.
- Browse document metadata and open original text in an inline detail view.
- Show loading, empty, missing-document, and failure states, with manual retry.
- Check application liveness separately from database readiness.
- Persist documents across API restarts and database container replacement using a named volume.

The web UI currently supports reading documents. Creation and file import use the API documentation or an HTTP client; there is no frontend upload form yet. UI copy is primarily Chinese.

## Architecture

```text
React + TypeScript (Vite, localhost:5173)
                  |
                  | HTTP / JSON
                  v
FastAPI (127.0.0.1:8000)
                  |
                  | SQLAlchemy 2 synchronous sessions + psycopg 3
                  v
PostgreSQL 18 (Docker Compose, 127.0.0.1:5432)
                  |
                  v
Docker named volume
```

Python and the frontend run on the host; only PostgreSQL runs in a container. Alembic migrations manage the database schema. Each document request uses its own session, while the application reuses an Engine and connection pool.

The `documents` table contains `id`, `title`, `source_url`, `created_at`, and nullable `content`. List responses omit content; the detail endpoint retrieves it when requested. Source URLs are metadata only: the application does not fetch their pages.

## Local setup

### Prerequisites

- Python 3.12
- Node.js 24 and npm
- Docker Desktop (or a working Docker Engine with Compose)
- Git

Development has been exercised on an Apple Silicon Mac. Cross-platform setup has not yet been verified. Python dependencies are pinned in `backend/requirements.txt`; npm dependencies use `frontend/package-lock.json`. Compose uses `postgres:18-bookworm`, which tracks patch updates within that image line.

Clone this repository using its GitHub URL, then run the following from the repository root.

### 1. Install dependencies

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
```

If this is an existing checkout with a working virtual environment, reuse it rather than recreating it.

### 2. Configure the database

For a new checkout, copy the example without overwriting an existing local configuration:

```bash
cp -n .env.example .env
chmod 600 .env
```

Edit `.env` locally and replace all three placeholders:

- `POSTGRES_DB`: a local database name, such as `nitobei`.
- `POSTGRES_USER`: a local database user, such as `nitobei_app`.
- `POSTGRES_PASSWORD`: a long, unique random password.

Keep `POSTGRES_HOST=127.0.0.1` and `POSTGRES_PORT=5432` for the supplied setup. Follow the quoting instructions in `.env.example` for passwords containing spaces or dollar signs. Do not URL-encode the password; the backend constructs the connection URL from separate values.

`.env` is ignored by Git. Never place database credentials in frontend code or commit them. The Compose initialization account has database administration privileges and is intended for local development, not as a production least-privilege account.

These values initialize an **empty** database volume. Editing them later does not rename an existing database/user or rotate its password.

### 3. Start PostgreSQL and apply migrations

Make sure Docker is running, then execute:

```bash
docker compose up -d --wait --wait-timeout 90 db
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m alembic current
```

The database port is bound only to `127.0.0.1`. The final command should report the current migration as `(head)`.

### 4. Start the API

In one terminal, from the repository root:

```bash
.venv/bin/python -m uvicorn main:app --app-dir backend --reload
```

- API documentation: <http://127.0.0.1:8000/docs>
- Liveness: <http://127.0.0.1:8000/health>
- Database readiness: <http://127.0.0.1:8000/ready>

The API root `/` has no page and returns 404. This is expected.

### 5. Start the frontend

In a second terminal, from the repository root:

```bash
npm --prefix frontend run dev -- --port 5173 --strictPort
```

Open <http://localhost:5173/>. `--strictPort` stops startup if the port is occupied instead of silently switching away from the configured CORS origins.

The frontend API address is currently defined in `frontend/src/api.ts` as `http://127.0.0.1:8000`. CORS permits GET requests from `localhost:5173` and `127.0.0.1:5173`. Keep these addresses for the current local workflow.

## Try the document workflow

A new database starts empty; development demo records are not bundled with the repository.

1. Create a small UTF-8 `.txt` file containing your own technical notes.
2. Open the API documentation at `/docs`.
3. Expand `POST /documents/import` and choose **Try it out**.
4. Enter a nonblank title, select your text file, and execute the request.
5. Expect HTTP **201** with the new document's ID and metadata.
6. Open the frontend and refresh the document list.
7. Select the document's **查看原文** action to read its content.

You can also use `POST /documents` to create metadata without a body. Those records appear in the list and show a no-content state in the detail view. Submitted source URLs are not crawled.

## API overview

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Application liveness; does not query PostgreSQL |
| GET | `/ready` | Execute `SELECT 1`; return 200 or 503 |
| POST | `/documents` | Create metadata from JSON; return 201 |
| POST | `/documents/import` | Import multipart `title` and `file`; return 201 |
| GET | `/documents` | List metadata in ascending ID order |
| GET | `/documents/{document_id}` | Read metadata and nullable original content |

Validation errors return 422. Import additionally returns 413 for excessive file content and 415 for unsupported extensions. Missing documents return 404. Document endpoints return a generic 503 for classified database connection failures without exposing connection credentials.

## Tests and checks

From the repository root, with dependencies installed, `.env` configured, and PostgreSQL running:

```bash
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest -q
.venv/bin/python -m pip check
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
```

The `RUN_POSTGRES_TESTS=1` switch enables real PostgreSQL integration tests. Without it, the current suite runs 43 tests and skips 29 database tests. Some backend tests use mocks; integration tests use real PostgreSQL. The integration fixture creates uniquely named disposable databases and drops only those databases afterward. Its configured account needs permission to create databases. Run these tests against the local development instance, not a production database.

The last recorded feature-stage validation reported **72 backend tests**, **19 frontend tests**, and passing frontend lint/build. These are historical local results in [Day 09](docs/day-09.md), not a CI badge or a claim that every fresh environment has been verified.

Recorded experiments include:

- Container replacement retaining a record in the same named volume.
- Migration upgrade → downgrade → upgrade in a separate test database.
- Document persistence after an API restart.
- Database outage producing a document error while `/health` stays available.
- Database recovery followed by successful manual UI retry without restarting the API.
- Exact comparison of imported text against its stored database content.

See the [development journal](docs/) for scope, implementation notes, and verification details.

## Stopping and restarting

Press `Ctrl+C` in the API and frontend terminals to stop their development servers. To stop PostgreSQL while retaining data:

```bash
docker compose stop db
```

Restart it with the same Compose startup command shown above. Do not use `docker compose down -v` unless you intentionally want to delete the project's database volume. Persistence is not a backup. Migration downgrades that drop tables also delete their records; upgrading again does not recover those records.

## Current limits

- Local development prototype: no authentication, authorization, rate limiting, or public deployment hardening. Do not expose it as a public service as-is.
- File content is limited to 1 MiB; this is not a total HTTP request-body limit. Multipart parsing may use temporary buffering.
- Imports are synchronous, with no background queue or idempotency mechanism. Do not blindly retry a POST if its outcome is unknown.
- No frontend upload form, pagination, automatic retry, or frontend request deadline.
- Detail selection is page state, with no independent document URL yet.
- No search, generated answers, citation linking, embeddings, PDF/OCR, crawling, or user accounts.
- No CI workflow or cloud deployment yet.

## Next milestones

- Complete the browser import workflow.
- Introduce background processing when document processing requires it.
- Add PostgreSQL full-text retrieval and a small evaluation set.
- Add one model provider with verifiable evidence citations and quality/cost evaluation.
- Add CI and reproducible deployment instructions.

These are planned directions, not completed features. Vector or hybrid retrieval will be considered only after evaluation demonstrates a need.

## Repository guide

```text
backend/             FastAPI routes, database access, models, and schemas
backend/migrations/  Alembic schema migrations
backend/tests/       Isolated and PostgreSQL integration tests
frontend/            React application and UI tests
docs/                Development journal and learning notes
compose.yaml         Local PostgreSQL service and persistent volume
.env.example         Configuration template without real credentials
```

## License

Original project code is licensed under the [MIT License](LICENSE). Copyright (c) 2026 Xi Qiao.

Third-party dependencies and assets remain subject to their respective licenses. See [Third-party notices](THIRD_PARTY_NOTICES.md) for the Vite starter assets and their provenance.
