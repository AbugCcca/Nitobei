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

## Still not done

- No CI yet; the README statement about that stays until GitHub Actions is added.
- Nothing from the daily collection pipeline exists yet. That starts next: the pgvector image, a package layout with a CLI, and the first pipeline tables.
