# Nitobei

[中文](README.md) · **English**

Nitobei is a technical document library I'm building. It currently lets you import a text note through the API, store it in PostgreSQL, and browse and read it in a web page.

I want to grow it into a tool that can search documents and answer questions with links back to the source text. So far, the working pieces are import, storage, and reading. Search and AI answers are still ahead, and the web UI does not have an upload form yet.

## What it looks like

The library shows each document's title, source link, and creation time. Selecting **查看原文** (View original) opens its body below the list.

![Nitobei document library with two local demo records, a refresh button, and View original actions](docs/screenshots/overview.jpg)

The reader keeps blank lines, indentation, and Chinese text. It displays plain text without parsing Markdown or HTML.

![An expanded document showing its original indentation, blank lines, and English and Chinese text](docs/screenshots/document-detail.jpg)

These screenshots show the actual local app on October 2, 2026, using demo records already in the development database. A fresh database starts empty. The interface is primarily Chinese. Its “evidence citations and quality evaluation” subtitle describes the intended direction; the green connection card only checks that the API responds, not that the database is available. [Capture notes](docs/screenshots/README.md)

## A few decisions along the way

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

When finished, press `Ctrl+C` in both terminals and run `docker compose stop db`. This retains the database; `docker compose down -v` deletes its volume.

## Code and API

```text
React + TypeScript + Vite
          │ HTTP / JSON
          ▼
       FastAPI
          │ SQLAlchemy 2 + psycopg 3
          ▼
    PostgreSQL 18
```

Alembic manages the schema. The `documents` table currently has five fields: `id`, `title`, `source_url`, `created_at`, and `content`. Content is nullable so records containing only a title and source can still be read.

| Endpoint | Purpose |
| --- | --- |
| `POST /documents/import` | Upload `title` + `file` and save the text; return `201` |
| `POST /documents` | Create a title and optional source link from JSON, without a body |
| `GET /documents` | Return metadata in ascending ID order, without document bodies |
| `GET /documents/{id}` | Read a document and its body; return `404` if absent |
| `GET /health` | Check the API without accessing the database |
| `GET /ready` | Run `SELECT 1`; return `200` on success or `503` if the database check fails |

Source links are metadata only; their pages are not fetched. The text import endpoint does not accept a source link. Oversized files return `413`, unsupported extensions return `415`, and invalid titles or text return `422`. The 1 MiB limit applies to file content, not the entire HTTP request.

Starting points: [API routes](backend/nitobei/documents.py) · [Database configuration](backend/nitobei/database.py) · [Migrations](backend/migrations/versions/) · [Document list](frontend/src/DocumentList.tsx) · [Original-text reader](frontend/src/DocumentDetail.tsx)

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

Tests cover file byte limits, Unicode and whitespace preservation, failure responses when commits fail, and frontend empty, error, retry, and document-switching states. [Day 09](docs/day-09.md) records the full results from that stage and the actual database outage experiment.

## Next steps

- [ ] Add a browser upload form to complete import and reading within the web UI.
- [ ] Build an initial search using PostgreSQL full-text search, with a fixed set of questions to check whether it finds the right passages.
- [ ] Once retrieval works, connect a model for answers with verifiable source excerpts, and track quality and cost.

This version is for local development and demos. There are no accounts or permissions, editing, pagination, PDF/OCR, web crawling, CI, or deployment workflow yet. The immediate focus is the existing text workflow.

## Development and license

I use ChatGPT and Codex during development; the stage notes are in [docs/](docs/).

Original code is licensed under the [MIT License](LICENSE), © 2026 Xi Qiao. See [Third-party notices](THIRD_PARTY_NOTICES.md) for dependency and asset notices.
