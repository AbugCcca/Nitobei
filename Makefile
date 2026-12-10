# Common development commands. Run `make help` for the list.
# Every target runs from the repository root and works on Linux and macOS.

PY ?= .venv/bin/python
COMPOSE ?= docker compose
NPM ?= npm --prefix frontend

.DEFAULT_GOAL := help
.PHONY: help setup env db-up db-stop migrate api web test test-all lint build check

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  make %-10s %s\n", $$1, $$2}'

setup: ## Create .venv with Python 3.12, install dependencies and the `nitobei` command
	@if command -v uv >/dev/null 2>&1; then \
		uv venv --python 3.12 .venv && \
		uv pip install --python $(PY) -r backend/requirements.txt && \
		uv pip install --python $(PY) --no-deps -e .; \
	else \
		python3.12 -m venv .venv && \
		$(PY) -m pip install -r backend/requirements.txt && \
		$(PY) -m pip install --no-deps -e .; \
	fi
	$(NPM) ci

env: ## Create .env with a random local database password (skips if .env exists)
	@if [ -e .env ]; then echo ".env already exists; leaving it unchanged."; exit 0; fi; \
	umask 077; \
	pw=$$(python3 -c 'import secrets; print(secrets.token_hex(24))'); \
	sed -e 's/^POSTGRES_DB=.*/POSTGRES_DB=nitobei/' \
	    -e 's/^POSTGRES_USER=.*/POSTGRES_USER=nitobei_app/' \
	    -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$$pw/" \
	    .env.example > .env; \
	echo "Created .env (mode 600) with database nitobei and user nitobei_app."

db-up: ## Start PostgreSQL and wait until it is healthy
	$(COMPOSE) up -d --wait --wait-timeout 90 db

db-stop: ## Stop PostgreSQL and keep its data volume
	$(COMPOSE) stop db

migrate: ## Apply Alembic migrations and show the current revision
	$(PY) -m alembic upgrade head
	$(PY) -m alembic current

api: ## Run the FastAPI server on 127.0.0.1:8000 with reload
	$(PY) -m uvicorn nitobei.main:app --app-dir backend --reload

web: ## Run the Vite dev server on port 5173
	$(NPM) run dev -- --port 5173 --strictPort

test: ## Run backend and frontend tests that need no database
	$(PY) -m pytest -q
	$(NPM) test

test-all: ## Run all tests, including PostgreSQL integration tests (needs `make db-up`)
	RUN_POSTGRES_TESTS=1 $(PY) -m pytest -q
	$(NPM) test

lint: ## Lint the frontend
	$(NPM) run lint

build: ## Type-check and build the frontend
	$(NPM) run build

check: test lint build ## Run the checks that need no database (CI also runs test-all)
