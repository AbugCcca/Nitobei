# Day 09 — Read document details in React

## Initial inspection and scope

Started with a clean Git checkout. Read Day 08, existing route order, the deferred nullable content model, response schemas, session lifecycle, tests, and React component/API organization. Checked live listeners and Docker status rather than relying on recorded PIDs. No new dependency, schema migration, CORS change, or document mutation is required.

## Backend

Added GET `/documents/{document_id}` with the four existing metadata fields plus nullable `content`. The existing metadata response remains unchanged for list, creation, and import. The detail query explicitly undefer-loads content in its SELECT using the existing per-request Session and shared Engine.

IDs must be integers from 1 to 2,147,483,647, matching the PostgreSQL integer primary key. Invalid IDs return 422; valid but absent IDs return 404. Database connection failures reuse generic 503 handling. Other database/programming errors retain the existing 500 behavior instead of being mislabeled as outages.

The literal POST `/documents/import` route remains before the dynamic route. Regression tests exercise successful import and unsupported extension behavior with the detail route registered. GET `/documents/import` is not an import operation and currently reaches ID validation (422); POST continues to resolve to the upload handler.

List queries retain deferred content loading and metadata-only serialization. Sending every body in a list would increase database reads, network traffic, and browser memory even when a user only wants titles. Details load one body on demand.

## Frontend and concepts

Each list item now has a View original action, with its document title in the accessible name. The selected ID renders a simple in-page detail component, keyed by ID. A selection change unmounts the old instance, clears its state immediately, and aborts its request. An aborted-response guard also handles transports that deliver a late result despite cancellation. Old text cannot become the new selection's body.

Detail states distinguish loading, success, missing document (404), generic failure, and successful null content. Retry is explicit; a ref guards duplicate clicks. HTTP status information is preserved by the shared HttpError class, while payload validation reuses the metadata guard and additionally requires matching ID and string-or-null content. Missing or invalid content fields are rejected rather than silently treated as null.

`null` means no body is present, as with old metadata-only records. An empty string is a present string of length zero; it is not silently converted to the no-body state. The import endpoint rejects empty content, but the reader still accurately distinguishes the two values.

The body is a React string child inside a pre element. React creates text rather than interpreting it as HTML; no dangerouslySetInnerHTML or Markdown parser is used. CSS `white-space: pre-wrap` preserves spaces and line breaks, and `overflow-wrap: anywhere` wraps long lines on narrow screens. HTML-looking text remains literal text, including script or image tags.

## Automated verification

```bash
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest -q
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

- Backend: **72 passed** in isolated PostgreSQL databases, with two pre-existing Starlette/httpx/AnyIO deprecation warnings.
- Frontend: **19 passed**, lint clean, TypeScript/Vite production build successful.
- Real PostgreSQL tests cover detail content preservation, null content, unchanged metadata responses, absent and invalid IDs, and import routing regression.
- Simulated backend tests cover unavailable connections, pool exhaustion, unrelated database/programming errors, rollback, and session cleanup for the new detail route.
- Mocked-fetch frontend tests cover literal HTML text (no img/script elements), whitespace preservation, null versus empty string, 404, 503 retry recovery, invalid response fields/ID, and switching documents with a delayed stale response. These are automated tests, not browser claims.

## Actual browser and outage verification

Verified the old API process command before stopping it to load the new route. The updated API runs as PID 3035. Opened the actual local React page in the Codex in-app browser and activated the list actions:

- ID **4** displayed the existing technical note about bounded UTF-8 imports and transactions, including indentation, blank lines, and the multilingual final line.
- ID **3** displayed the no-body message, consistent with its actual null content.
- A separate read-only SQL/HTTP comparison confirmed that both detail responses exactly match PostgreSQL content. IDs remain `[3, 4]`; no development records were inserted, edited, or deleted.

Stopped PostgreSQL with `docker compose stop --timeout 10 db`, then selected ID 4 from the loaded list. The detail area showed an explicit load failure and Retry original button, without the previous record's text. Actual HTTP checks confirmed detail **503** and `/health` **200**.

Restored PostgreSQL using `docker compose up -d --wait --wait-timeout 90 db`. After healthy status, manually activated Retry original in the browser: ID 4's body returned using the same API process. `/ready` returned 200. Visually inspected the resulting narrow browser viewport: text wraps within the detail card. No browser HTML-injection fixture was added to development data; that assertion is covered by the automated DOM test above.

## Final state and limitations

- PostgreSQL healthy on `127.0.0.1:5432`, existing volume retained.
- FastAPI PID **3035**, `127.0.0.1:8000`.
- Existing Vite PID **1821**, `127.0.0.1:5173`.
- Browser tab retained with ID 4's original text.

Selection lives only in local React state; there is no shareable detail URL or router. There is no automatic polling, retry, request deadline, or body pagination. The currently loaded list/health card is not continuous monitoring. No upload form, background task, search, or AI functionality was added.

Reviewed staged changes and checked for real environment credentials before creating a local commit. No push is performed.
