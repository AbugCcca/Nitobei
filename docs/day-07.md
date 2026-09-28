# Day 07 — Display PostgreSQL documents in React

## Starting state and scope

Inspected Git status, `docs/day-06.md`, the existing React page, npm configuration, API responses, and listening processes before implementation. The checkout initially had no uncommitted changes. There was no frontend test runner. The existing API returned demonstration document ID 3. The previous API restart persistence experiment is already recorded in Day 06; it was not deliberately repeated.

On resuming this task, neither port 8000 nor 5173 had a listener, and Docker Desktop was stopped. Started Docker Desktop and restored the existing Compose database without deleting its volume. An initial Uvicorn invocation using `backend.main:app` failed because the project uses imports relative to the backend directory; the existing layout requires `--app-dir backend`. No backend code changes were needed.

This milestone only adds a read-only list. The API contract, CORS configuration, migrations, database configuration, and existing records are unchanged.

## Implementation and data flow

- Centralized the existing public API address in `frontend/src/api.ts`. No frontend environment variable or database credential was added.
- `fetch` sends GET `/documents`. Check `response.ok` before decoding JSON: HTTP 503 is a completed HTTP response, so fetch normally resolves rather than throwing a network exception. Network failures reject the promise separately.
- Treat decoded JSON as `unknown`. Lightweight runtime checks validate the array and all four fields, including positive integer IDs, nonblank titles, nullable HTTP/HTTPS sources, and parseable timezone-bearing timestamps. Duplicate IDs or any malformed record reject the entire payload. TypeScript alone cannot validate incoming JSON.
- React state distinguishes loading, success, empty, and failed. Only a validated successful empty array shows the empty message. Refresh clears old records, so stale data never looks like a successful refresh.
- A synchronous ref guard plus a disabled button prevents overlapping user refreshes. Each effect owns an AbortController; cleanup cancels its request, and aborted results/errors cannot update state. This also handles StrictMode's development effect cleanup and replay.
- Rendering shows the title, a safe source link (`noopener noreferrer` in a new tab), or the existing-language missing-source message. Creation time is formatted in the browser's local timezone with `zh-CN`; the original timestamp is retained in the time element.
- Preserved the page design and independent basic health card. GET `/health` runs on mount and does not certify database availability. List refresh only reloads documents.

## Automated frontend checks

Added Vitest 5.0.2, React Testing Library 16.3.3, and jsdom 30.1.1 as npm development dependencies, recorded in package.json and package-lock.json. No request or state management library was added.

```bash
npm --prefix frontend run lint
npm --prefix frontend run build
npm --prefix frontend test
```

All passed: lint clean, TypeScript/Vite production build successful, **10 tests passed**. The installation reported zero audit vulnerabilities; the optional fsevents install script was not approved or required for these checks.

These are simulated fetch tests, not PostgreSQL integration tests: successful rendering and nullable sources, empty list, 503 with independent successful health, retry recovery, stale-result removal, duplicate-click prevention, malformed payloads, network failure, and cleanup/late-response behavior. The empty-list test does not delete development data.

## Actual browser and database fault experiment

Opened `http://127.0.0.1:5173/` in the Codex in-app browser. The real page showed the existing healthy backend card and the demonstration title, clickable source, and readable creation time. A separate actual GET `/documents` confirmed that this title belongs to ID **3**, with source `https://fastapi.tiangolo.com/` and timestamp `2026-09-28T15:31:44.156749Z`. The UI does not display the ID itself.

```bash
docker compose stop --timeout 10 db
curl -s -o /dev/null -w 'health: %{http_code}\n' http://127.0.0.1:8000/health
curl -s -o /dev/null -w 'documents: %{http_code}\n' http://127.0.0.1:8000/documents
docker compose up -d --wait --wait-timeout 90 db
```

With PostgreSQL stopped, activated the page's refresh button. The old document disappeared and the page showed an explicit loading failure and retry button, never the empty-list message. Actual HTTP checks returned `/health` **200** and `/documents` **503**. Reloaded the page while PostgreSQL remained stopped: a fresh health request still produced the healthy card alongside the failed document list.

After restoring PostgreSQL to healthy, activated Retry in the same browser page. The demonstration list returned without restarting the API. Inspected the resulting page visually and retained the browser tab. These are actual browser interactions performed by the agent, separate from mocked automated tests; no Swagger manual verification is claimed for this stage.

## Final verification and limitations

Final `alembic current` reports `331194f5b744 (head)`. GET `/ready` returns 200 with database status ok. GET `/documents` still returns exactly the original ID 3 record. No records or volumes were deleted or created during this milestone.

Processes verified with lsof at completion:

- FastAPI: PID **1841**, `127.0.0.1:8000`.
- Vite: PID **1821**, `127.0.0.1:5173`.
- PostgreSQL: `nitobei-db-1`, healthy, `127.0.0.1:5432`.

Start commands used:

```bash
.venv/bin/python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Known limits: no pagination, polling, automatic retry, creation form, import, search, or AI features. A stalled HTTP request has no explicit frontend deadline and remains loading until it resolves, fails, or is canceled on unmount. Health status is a mount-time observation, not continuous monitoring. Runtime date validation is intentionally lightweight, not a full calendar validator. These local development servers are not production deployment processes.

Reviewed the staged diff and checked that real environment credentials, build outputs, and installed dependencies are excluded before creating the local commit. No push is performed.
