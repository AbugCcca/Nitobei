# Day 10 — Move development to Ubuntu

## Why

Days 01–09 were built on an Apple Silicon Mac. From now on, an always-on Ubuntu 24.04 laptop (Lenovo Legion Y9000P, RTX 5090 Laptop GPU, 62 GB RAM) is the single source of truth: PostgreSQL, the file store, every API and the nightly pipeline all run there. The Mac becomes a remote client. Before adding the collection pipeline, the existing project has to install, test and run on Linux without manual fixes.

## Fresh clone and baseline

Cloned `main` at `3233e39` into a new working folder instead of reusing the old Mac-era checkout, so the old copy stays untouched until the new one is proven.

- The backend virtual environment was created with `uv venv --python 3.12` (Python 3.12.16). The terminal's default Python is a conda 3.13 base environment; the project never touches it.
- Without PostgreSQL: **43 passed, 29 skipped**. With `RUN_POSTGRES_TESTS=1` against the Docker database: **72 passed** in 2.5 s. Temporary test databases were cleaned up.
- Frontend: **19 passed**, lint clean, production build successful.
- `.env` was created with a 48-character random hexadecimal password, mode 600, ignored by Git. Alembic reached `65e8857bcc52 (head)`.

## Makefile

Added a `Makefile` so the common commands are the same on Linux and macOS, and `make` alone prints the list:

| Target | Does |
| --- | --- |
| `setup` | Creates `.venv` with Python 3.12 (uv when available, otherwise `venv` + pip) and runs `npm ci` |
| `env` | Creates `.env` with a random database password; never overwrites an existing file |
| `db-up` / `db-stop` | Starts PostgreSQL and waits for the health check / stops it and keeps the volume |
| `migrate` | Applies Alembic migrations and prints the current revision |
| `api` / `web` | FastAPI on `127.0.0.1:8000` with reload / Vite on port 5173 |
| `test` / `test-all` | Tests without a database / all tests including PostgreSQL |
| `lint` / `build` / `check` | Frontend lint / build / everything CI will run |

`make env` reuses the existing `.env.example` and only replaces the three database values, so new settings added to the example later still flow through.

## README

Both READMEs now say the project is verified on Apple Silicon macOS and Ubuntu 24.04, add a `make` quick start, and add an Ubuntu preparation section: Docker from the official apt repository, joining the `docker` group (it only takes effect after logging in again), Node.js through nvm, uv for Python, and why an active conda environment does not need to be deactivated. The original manual steps are kept.

## Dependency audit

`npm audit` reported 15 known vulnerabilities (11 moderate, 4 high), all in development tooling: vite 8.3.0–8.3.2, vitest's mocker, undici, minimatch, source-map-js and zod. They only affect the local development server. `npm audit fix` resolved all 15 with in-range minor upgrades; `package.json` did not change, only `package-lock.json`.

## Verification

```bash
make check
make db-up && make migrate && make test-all
```

- `make check`: backend 43 passed / 29 skipped, frontend 19 passed, lint and build clean.
- `make test-all`: backend **72 passed**, frontend **19 passed**.
- `make setup` from scratch in a temporary directory, then `make api` and `make web`: `/health`, `/ready` and the front page all returned 200.
- After the working folder was renamed, `.venv` was rebuilt with `make setup` (virtual-environment scripts store absolute paths) and `make check` passed again. `compose.yaml` pins `name: nitobei`, so the rename does not orphan the database volume.

## pgvector image

`compose.yaml` now uses `pgvector/pgvector:0.8.7-pg18-bookworm`: the official PostgreSQL 18 bookworm image with pgvector built in. Choosing the bookworm variant keeps the same Debian release, and therefore the same text collation, as the previous `postgres:18-bookworm`, so the existing volume is reused without reindexing. After the switch the server is still 18.7, `vector 0.8.7` appears in `pg_available_extensions`, and the Alembic revision is unchanged.

The extension is only made available. `CREATE EXTENSION vector` and any `vector(n)` column wait for milestone 2: the column size depends on the embedding model (BGE-M3 or Qwen3-Embedding), and choosing the wrong one would mean another migration and re-embedding everything.

## Package layout and CLI

The five backend modules moved from `backend/*.py` into `backend/nitobei/` with `git mv`, so history follows them. Imports, Alembic's `env.py`, the tests, the Makefile and the README links were updated. `.env` is now found two directories above `database.py` instead of one.

`pyproject.toml` makes the backend an installable package (version `2.0.0.dev0`) with a `nitobei` console command. `backend/requirements.txt` still pins the full tested dependency set; `make setup` installs it first and then the package itself in editable mode with `--no-deps`, so the pins stay authoritative.

The CLI starts with two commands that are useful on their own:

- `nitobei db-check` exits 0 when PostgreSQL answers and 1 otherwise, without printing any connection settings. It is the first thing a systemd timer can call.
- `nitobei topics` lists the weekday topics, which is the input of the pipeline's plan step.

`nitobei run daily` will be added here as the pipeline steps are built.

## Pipeline tables

Migration `9c2d4e7a1b30` adds eight tables. `deliveries` was moved to Hive, which now has its own folder, because laying out and sending the brief is Hive's job.

| Table | Rule enforced by PostgreSQL |
| --- | --- |
| `topics` | Weekday 1–7 (ISO, Monday = 1); at most one enabled topic per weekday (partial unique index); unique slug |
| `sources` | Kind is `arxiv`, `hf_daily` or `rss`; kind + URL unique |
| `items` | One row per paper: unique canonical key and unique arXiv ID; the ID may not end in a version (`v2`); the content hash must be 64 lowercase hex characters |
| `item_sightings` | One row per item, source and day, so running the same day twice adds nothing; deleting an item removes its sightings; a source with sightings cannot be deleted |
| `digests` | One digest per kind and date; `ready_at` is set exactly when the status is `ready` |
| `digest_entries` | Rank ≥ 1 and unique within a digest, each item at most once; citations must be a JSON array; an item used in a digest cannot be deleted |
| `job_runs` | Status `running`, `succeeded`, `failed` or `skipped`; `finished_at` is set exactly when not running; a step of a day's job cannot run twice at once, but a retry can start after a failure |
| `outbox_events` | Unique `dedupe_key` (for example `digest.ready:daily:2026-11-20`), so a re-run cannot emit an event twice; payload must be a JSON object; partial index on unpublished events for Hive |

PostgreSQL reports a blocked `ON DELETE RESTRICT` as SQLSTATE `23001` (restrict violation), not `23503` (foreign key violation). My first version of the tests expected the wrong code; the schema itself was right.

The migration seeds the five weekday topics from the plan (LLM, world models, embodied AI, video generation and AI comics, Friday picks) with their arXiv categories and keywords, plus the arXiv API and Hugging Face Daily Papers sources. They are starting data and can be edited later from the web UI. Topics are not yet linked to specific sources: arXiv queries use each topic's categories, and Hugging Face Daily Papers and RSS feeds are global.

The ORM models in `models.py` declare the same constraints and indexes. A test runs Alembic's `compare_metadata` against a freshly migrated database and fails on any difference, so the models and migrations cannot drift apart.

## Verification

- `RUN_POSTGRES_TESTS=1 pytest`: **87 passed**: 72 existing, 5 CLI, and 10 schema tests covering every rule in the table above, the seed data, model/migration agreement, and downgrading to the documents-only revision without losing documents.
- `make check`: backend 48 passed / 39 skipped, frontend 19 passed, lint and build clean.
- `make setup` in a fresh clone: the editable install works and `nitobei --version` prints `2.0.0.dev0`.
- `make migrate` on the development database: `9c2d4e7a1b30 (head)`; `nitobei topics` prints Monday to Friday. Only `nitobei` and `postgres` databases remain afterwards.

## Still not done

- No CI yet; the README statement about that stays until GitHub Actions is added.
- Next: the arXiv client with a shared rate limiter (one request every 3 seconds, one connection), Atom parsing and ID normalisation, tested against saved responses.
