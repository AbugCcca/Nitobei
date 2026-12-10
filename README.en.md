# Nitobei

[中文](README.md) · **English**

[![CI](https://github.com/AbugCcca/Nitobei/actions/workflows/ci.yml/badge.svg)](https://github.com/AbugCcca/Nitobei/actions/workflows/ci.yml)

Nitobei is the module of A bug Lab that collects outside material; it is named after an ant with pincer-like mandibles. Each day it fetches new arXiv papers for that day's topic, deduplicates them, and stores them in PostgreSQL. Next, a model will summarise them with citations to specific paper IDs, and the hub, Hive, will lay them out as an EPUB and send it to a Kindle in the morning.

What works now is **collection**: `nitobei run daily` stores a topic's papers for the past week completely. It can be re-run, and after a failure it resumes at the step that failed. Summaries, the digest and delivery are not built yet.

The original manual document library is still here: import a text note through the API, then browse and read it in a web page.

## Daily collection

Each weekday has a topic (Monday LLMs, Tuesday world models, Wednesday embodied AI, Thursday video generation and AI comics, Friday weekly picks). A topic is a set of arXiv categories and keywords stored in the `topics` table; `nitobei topics` lists them.

```text
$ nitobei run daily --date 2026-12-04
nitobei run daily 2026-12-04 (America/New_York)
plan     succeeded    #2   综合推荐（论文、课程、讲座） (weekly-picks), 2026-11-28T05:00 .. 2026-12-05T05:00 UTC
collect  succeeded    #3   fetched 3706 over 7 day(s): 3179 new, 0 updated, 3206 new sightings
```

Run it again and both steps show `done earlier`, with no request to arXiv.

- **Two steps, safe to re-run.** `plan` reads the day's topic and fixes the time window; `collect` fetches what was planned and stores it. Every attempt of every step is a row in `job_runs`. After a failure, the next run resumes at the failed step; `--rerun plan` or `--rerun collect` forces a step and everything after it. Only one process can run a given day (a PostgreSQL advisory lock).
- **Complete or failed.** The window is fetched one day at a time; each day is paged until arXiv's reported total, then the count is checked. Missing results or an oversized day fail the step, nothing is written, and nothing is silently cut short.
- **Progress per topic.** A window starts three days before the same topic's previous window ended, to cover arXiv's announcement delay. A paper seen twice is stored once, with another row in `item_sightings`.
- **Polite to arXiv.** Every request goes through one shared rate limiter, at most one every 3 seconds, with a descriptive User-Agent, as the [arXiv API terms of use](https://info.arxiv.org/help/api/tou.html) ask.

The design, the problems a review found, and real runs are in [Day 11](docs/day-11.md) (arXiv client and rate limiter) and [Day 12](docs/day-12.md) (the collection pipeline).

## Manual document library

The library shows each document's title, source link, and creation time. Selecting **查看原文** (View original) opens its body below the list.

![Nitobei document library with two local demo records, a refresh button, and View original actions](docs/screenshots/overview.jpg)

The reader keeps blank lines, indentation, and Chinese text. It displays plain text without parsing Markdown or HTML.

![An expanded document showing its original indentation, blank lines, and English and Chinese text](docs/screenshots/document-detail.jpg)

These screenshots show the actual local app on October 2, 2026, using demo records already in the development database. A fresh database starts empty. The interface is primarily Chinese. Its “evidence citations and quality evaluation” subtitle describes the intended direction; the green connection card only checks that the API responds, not that the database is available. [Capture notes](docs/screenshots/README.md)

### Decisions in the document library

**Keep the text import small and complete.** The API accepts UTF-8 `.txt` files up to 1 MiB, including files with a BOM, and rejects blank content and invalid encoding. It removes a leading BOM and preserves the remaining whitespace and line endings. The title and body are committed in one transaction; `201` is returned only after that commit succeeds. Small files are processed synchronously, without a task queue at this stage. [Implementation](backend/nitobei/documents.py) · [Development notes](docs/day-08.md)

**Load titles first, then the selected body.** The list query reads metadata without loading every document's text. Opening a document requests its body separately. Switching documents cancels the previous request and ignores late results, so a slow response for the first document cannot appear under the second one. [Reader component](frontend/src/DocumentDetail.tsx) · [Tests](frontend/src/DocumentDetail.test.tsx)

**A disconnected database is different from an empty library.** `/health` checks the API; `/ready` checks the database connection. A recorded outage experiment stopped PostgreSQL: `/health` still returned `200`, the document request returned `503`, and the page showed an error. After the database came back, a manual retry loaded the text through the same API process. [Failure and recovery notes](docs/day-09.md)

Development started with a frontend talking to a backend, then added [persistent storage](docs/day-03.md), [schema migrations](docs/day-05.md), [the document list](docs/day-07.md), [text import](docs/day-08.md), and [original-text reading](docs/day-09.md). The [docs/](docs/) directory keeps the implementation notes, checks, and unfinished work from each stage.

## Run locally

You need Python 3.12, Node.js 24, and Docker Compose. Verified environments are an Apple Silicon Mac and Ubuntu 24.04; other platforms have not been verified. PostgreSQL runs in a container, while the API and frontend run on the host.

### Quick start (make)

Common commands live in the [Makefile](Makefile); `make help` lists them all. After cloning:

```bash
make setup     # create .venv and install backend + frontend dependencies (uses uv if installed)
make env       # create .env with a random database password; never overwrites an existing .env
make db-up     # start PostgreSQL
make migrate   # apply database migrations
make api       # terminal 1: start the API
make web       # terminal 2: start the frontend
make check     # tests, lint, and build that need no database
make test-all  # full test suite, including PostgreSQL integration tests
```

The sections below explain each step and how to do it by hand.

### Preparing Ubuntu 24.04

Ubuntu 24.04 ships with Python 3.12. You also need:

- **Docker**: install `docker-ce` and `docker-compose-plugin` from Docker's apt repository by following [Docker's instructions](https://docs.docker.com/engine/install/ubuntu/), not the snap package. Then add yourself to the docker group so you don't need `sudo`; it takes effect after you log in again:

  ```bash
  sudo usermod -aG docker "$USER"
  ```

- **Node.js 24**: [nvm](https://github.com/nvm-sh/nvm) is recommended: `nvm install 24`.
- **uv** (optional): faster than venv plus pip; `make setup` uses it when available.

If your shell defaults to a conda Python, you don't need to deactivate it: every command calls `.venv/bin/python` directly.

### 1. Install dependencies

```bash
git clone https://github.com/AbugCcca/Nitobei.git
cd Nitobei

python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m pip install --no-deps -e .
npm --prefix frontend ci
```

If you already have a checkout and a working virtual environment, reuse them. Run all remaining commands from the repository root.

### 2. Configure and start the database

```bash
cp -n .env.example .env
chmod 600 .env
```

Open `.env` and replace the three placeholders: `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD`. For example, use `nitobei` as the database name and `nitobei_app` as the username, with your own password. Follow the template's single-quoting instructions if the password contains spaces or `$`. Keep the host and port at `127.0.0.1:5432`, and keep `.env` out of Git.

With Docker running:

```bash
docker compose up -d --wait --wait-timeout 90 db
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m alembic current
```

The last command should show `(head)`. A named volume retains the database. Once that volume has been initialized, editing `.env` does not recreate users or change their passwords.

### 3. Start the API and frontend

In the first terminal:

```bash
.venv/bin/python -m uvicorn nitobei.main:app --app-dir backend --reload
```

In a second terminal:

```bash
npm --prefix frontend run dev -- --port 5173 --strictPort
```

Open the [document library](http://localhost:5173/) or the [interactive API documentation](http://127.0.0.1:8000/docs). A fresh database shows **暂无文档** (No documents yet).

The frontend currently requests `127.0.0.1:8000`, and backend CORS allows GET requests from `localhost:5173` and `127.0.0.1:5173`, so keep these ports. A `404` at the API root `/` is expected; the API documentation is at `/docs`.

### 4. Import your first note

The repository includes a [sample text file](examples/transaction-notes.txt) you can upload directly:

```bash
curl --fail-with-body -i http://127.0.0.1:8000/documents/import \
  --form-string 'title=PostgreSQL transaction notes' \
  --form 'file=@examples/transaction-notes.txt;type=text/plain'
```

A successful request returns `201` and JSON containing `id`, `title`, `source_url`, and `created_at`. In the frontend, select **刷新列表** (Refresh list), then **查看原文** (View original) for the new note. You should see the file's contents.

Alternatively, open `POST /documents/import` in `/docs`, select **Try it out**, enter a `title`, choose a `.txt` file, and execute. Each successful import adds a new record; there is no deduplication or deletion yet.

### 5. Run a collection

This step really calls arXiv, so it needs the network:

```bash
.venv/bin/nitobei topics                          # list the weekday topics
.venv/bin/nitobei run daily                       # today's topic (New York time); weekends have none and are skipped
.venv/bin/nitobei run daily --date 2026-12-03     # catch up on a past day
```

The first run of a topic covers the past 7 days: anywhere from dozens to a few thousand papers. Friday's weekly picks has no keywords and takes about two minutes. The command exits `0` on success and `1` if a step failed, so a systemd timer can call it directly later.

When finished, press `Ctrl+C` in both terminals and run `docker compose stop db`. This retains the database; `docker compose down -v` deletes its volume.

## Code and API

```text
React + TypeScript + Vite              nitobei run daily (CLI)
          │ HTTP / JSON                   │            │ httpx, shared rate limiter
          ▼                               │            ▼
       FastAPI                            │          arXiv API
          │ SQLAlchemy 2 + psycopg 3      │
          ▼                               ▼
          PostgreSQL 18 + pgvector (Docker Compose)
```

Alembic manages the schema. Collection uses `topics` (the weekday topics), `sources` (data sources), `items` (one row per paper across the whole library, unique by arXiv ID without its version), `item_sightings` (which source showed a paper on which day) and `job_runs` (every attempt of every step). `digests`, `digest_entries`, `deliveries` and `outbox_events` already exist for the summary and delivery steps to come.

 The `documents` table currently has five fields: `id`, `title`, `source_url`, `created_at`, and `content`. Content is nullable so records containing only a title and source can still be read.

| Endpoint | Purpose |
| --- | --- |
| `POST /documents/import` | Upload `title` + `file` and save the text; return `201` |
| `POST /documents` | Create a title and optional source link from JSON, without a body |
| `GET /documents` | Return metadata in ascending ID order, without document bodies |
| `GET /documents/{id}` | Read a document and its body; return `404` if absent |
| `GET /health` | Check the API without accessing the database |
| `GET /ready` | Run `SELECT 1`; return `200` on success or `503` if the database check fails |

Source links are metadata only; their pages are not fetched. The text import endpoint does not accept a source link. Oversized files return `413`, unsupported extensions return `415`, and invalid titles or text return `422`. The 1 MiB limit applies to file content, not the entire HTTP request.

Starting points: [Daily job](backend/nitobei/pipeline/daily.py) · [Step runner and resume](backend/nitobei/pipeline/runner.py) · [arXiv client](backend/nitobei/collect/arxiv.py) · [Rate limiter](backend/nitobei/collect/http.py) · [CLI](backend/nitobei/cli.py) · [API routes](backend/nitobei/documents.py) · [Database configuration](backend/nitobei/database.py) · [Migrations](backend/migrations/versions/) · [Document list](frontend/src/DocumentList.tsx) · [Original-text reader](frontend/src/DocumentDetail.tsx)

## Verification

Checks that do not require a running PostgreSQL instance (same as `make check`):

```bash
.venv/bin/python -m pytest -q
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
```

PostgreSQL integration tests are skipped by default. Once `.env` is configured and the local database is running, run the complete backend suite:

```bash
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest -q
```

Integration tests create randomly named temporary databases and remove those test databases afterward. The configured account needs permission to create databases. Use a local development instance.

**Continuous integration**: every push runs [CI](.github/workflows/ci.yml) on GitHub Actions. It applies every migration to an empty PostgreSQL 18 + pgvector database, runs the full backend suite (integration tests included), then the frontend tests, lint and build. Tests never use the network; arXiv responses come from recorded samples, so CI needs no secrets.

Tests cover file byte limits, Unicode and whitespace preservation, failure responses when commits fail, and frontend empty, error, retry, and document-switching states. For collection they cover the rate limiter (with a fake clock), arXiv parsing and ID normalisation, per-day paging with count checks, re-runs that add no duplicates, resuming after a failure, recovery after a crash, and each topic's own time window. [Day 09](docs/day-09.md) records the full results from that stage and the actual database outage experiment.

## Next steps

Milestone 1: a digest arrives on the Kindle five weekdays in a row.

- [x] arXiv client: shared rate limiter, Atom parsing, ID normalisation ([Day 11](docs/day-11.md))
- [x] `nitobei run daily`: plan, collect, deduplicate and store; safe to re-run and resume ([Day 12](docs/day-12.md))
- [x] Continuous integration on GitHub Actions
- [ ] Model adapter: DeepSeek and OpenAI (both OpenAI-compatible), fixed output structure, and a server-side check that every cited paper ID exists
- [ ] Summary step: write `digests` and `digest_entries` and, in the same transaction, a `digest.ready` event (`outbox_events`)
- [ ] A systemd timer to run it, configured in `deploy/`
- [ ] First version of Hive: lay out the day's digest as an EPUB and deliver it through Send to Kindle or USB

After that (milestone 2): rank by vector similarity and community interest, and add "today's digest" and "source settings" pages.

This version is for local development: there are no accounts or permissions and no deployment yet.

## Development and license

I develop with AI assistance: ChatGPT and Codex early on, mostly Claude now. The stage notes are in [docs/](docs/).

Original code is licensed under the [MIT License](LICENSE), © 2026 Xi Qiao. See [Third-party notices](THIRD_PARTY_NOTICES.md) for dependency and asset notices.
