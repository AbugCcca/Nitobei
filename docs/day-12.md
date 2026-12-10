# Day 12 — `nitobei run daily`: plan and collect into the database

## Goal

Task 6 of milestone 1, brought forward ahead of the model adapter: real papers in the database first, so the summariser can later be tuned on real input. The job has two steps for now, **plan → collect**, and the rules every later step will inherit: each step can be re-run, running twice changes nothing, a failed run resumes at the step that failed, and nothing is reported as done unless it really is.

```bash
nitobei run daily                     # today in New York
nitobei run daily --date 2026-12-04   # a past day
nitobei run daily --rerun collect     # run collect (and later steps) again
```

Exit code 0 when every step succeeded or was skipped, 1 otherwise, so a systemd timer can tell.

## Step runner (`nitobei/pipeline/runner.py`)

- Every attempt is a row in `job_runs` (`running` → `succeeded` / `skipped` / `failed`, with the error text and a JSON `detail`).
- A step is **reused** instead of run when its **latest** attempt for that day finished, **and** that attempt is newer than the upstream result now in use. Its stored detail is handed to the next step.
- Once a step runs, every later step runs too. `--rerun STEP` starts that chain at STEP.
- The step's data and its `succeeded` mark are committed **in one transaction**. A failure rolls the data back and then records `failed` separately; there is never half a collect in the database.
- **Crashes:** the whole run holds a PostgreSQL advisory lock for `daily` + date. A second copy exits immediately. Once the lock is held, any `running` row for that day was left by a process that died: it is marked failed ("Abandoned") and the step runs again. This is also why the `uq_job_runs_one_running` index from Day 10 never blocks a restart.

## Plan

Reads the enabled topic for the ISO weekday. No topic (weekends) → `skipped`, and collect skips too.

The plan **freezes** the topic, categories, keywords and time window into its `detail`. Re-running collect uses what was planned, even if the topic was edited in the web UI in between; `--rerun plan` picks up the edit.

**Window, kept per topic.** It ends now, or at New York midnight for a past day. It starts where **the same topic's** previous successful collect ended, **minus a three-day overlap**. The first run of a topic covers 7 days. The window is never longer than 10 days (a week plus the overlap); if a topic was left out longer than that, the plan records `gap_from` and the CLI prints the stretch that was not collected.

Why the overlap: a paper only appears in the API once arXiv has *announced* it. One submitted on Thursday afternoon is announced on Sunday evening, so an exact "since last time" window would miss it for good. Papers seen in the overlap are stored once; a new sighting records that they came up again.

## Collect

The network part comes first; one write transaction follows.

- The window is split into **one-day segments**. For each day, `ArxivClient.fetch_range` sends the topic's categories, keywords (required when the topic has any) and the day as `submittedDate:[… TO …]` (GMT). It then pages until arXiv's reported total is reached.
- **Complete or failed, never partial.** If fewer entries arrive than arXiv reported (after retrying an empty page twice), the step fails with `IncompleteResults`. A single day with more than 3,000 papers fails with `RangeTooLarge` and a hint to narrow the topic. Either way nothing is written, and the next run fetches the window again.
- `items`: `INSERT … ON CONFLICT (canonical_key) DO UPDATE … WHERE (columns) IS DISTINCT FROM (new values)`, in batches of 1,000 rows (below PostgreSQL's bind-parameter limit). A paper is stored once and only updated when its metadata changed, e.g. a new version's abstract. `RETURNING (xmax = 0)` tells inserted rows from updated ones.
- `item_sightings`: `ON CONFLICT DO NOTHING` on (item, source, day).
- `sources.last_fetched_at` is updated.
- `detail` records the topic, window, each day's arXiv total, and fetched / new / updated / new sightings.

New migration `b7e1f3a2c4d5` adds `items.categories` (primary category first), for the filter and ranking step later.

Also fixed in passing: `pyproject.toml` listed only the `nitobei` package, so a non-editable install would have left out `nitobei.collect`. It now lists all three packages.

## Review and fixes

A review of the first version found three problems. I reproduced all three, then fixed them:

1. **Resume skipped a failed step.** After a success, `--rerun plan`, and a collect that then failed, a normal run reused the *old* successful collect. It reported success without fetching anything. Cause: the runner looked for any earlier success, not the latest attempt, and did not check it against the plan in use. Now only the latest attempt counts, and it must be newer than its upstream result.
2. **Hitting the 500-paper limit was recorded as a finished window.** Friday's real run fetched only the newest ~12 hours of a two-day window. Re-running could not get the rest back. The fix is the per-day complete paging above: no limit on the total, a count check, and a loud failure instead of truncation.
3. **Topics shared one progress marker.** A run of any topic moved the window forward for all of them, so a topic could lose the days between its own runs. Progress is now looked up by topic.

Regression tests cover each scenario.

## Tests

`test_run_daily.py` runs against a disposable migrated database. arXiv is replaced by a fake that answers each range the way arXiv does, and the clock is fixed:

- Monday collects the LLM topic, day by day (7 requests series), with keywords. Items, categories and sightings are stored.
- The same day twice: both steps reused, no fetch, counts unchanged. `--rerun collect`: 0 new / 0 updated / 0 new sightings; with a revised abstract, 1 updated.
- Failed collect resumes at collect. **Failure after `--rerun plan` is not hidden by the older success.** A collect older than a newer plan is not reused.
- **An incomplete day fails the step and writes nothing; an oversized day fails instead of truncating.** Writes are batched. A write failure leaves no rows.
- Weekend skipped. Abandoned `running` row recovered. Second copy refused while the lock is held.
- **Each topic keeps its own window** (video generation, then four other topics, then video generation again: the window starts at its own last run minus the overlap). Same topic next week overlaps by three days. A long gap is capped and reported. A past day ends at New York midnight.
- The frozen plan is used by collect; `--rerun plan` picks up topic edits. CLI output and exit codes.

`test_arxiv_range.py` covers the `submittedDate` range in the query and `fetch_range`: paging to the total, refusing an oversized range after one request, reporting missing results, retrying an empty page, and the half-open range.

Result: **177 passed** with PostgreSQL (176 before the CLI fix below); `make check` passes (112 passed, 65 skipped; frontend 19).

## Real runs (2026-12-05, a Saturday)

First version:

| Command | Result |
| --- | --- |
| `run daily` | plan and collect skipped: no topic on Saturday |
| `run daily --date 2026-12-04` (Friday, weekly picks) | 500 fetched, **hit the limit** (finding 2) |
| same again | both steps "done earlier", no request to arXiv |
| `--rerun collect` | 500 fetched, 0 new, 0 updated, 0 new sightings |
| `run daily --date 2026-12-03` (Thursday, video generation) | 48 fetched, 27 new, 48 sightings |

After the fixes, `run daily --date 2026-12-04 --rerun plan` (weekly picks: five categories, no keywords, 7-day window) took **2 min 15 s**. It fetched **3,706** papers, 3,179 of them new. Per day:

| Submitted (UTC day starting 05:00) | 11-28 | 11-29 | 11-30 | 12-01 | 12-02 | 12-03 | 12-04 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| arXiv total | 333 | 457 | 869 | 850 | 653 | 544 | 0 |

The totals add up to exactly the number fetched; the busiest day is well under the 3,000 limit. 4 December is still 0 because those papers had not been announced yet; next Friday's overlap covers them. A further plain run reused both steps.

## CI and README

`.github/workflows/ci.yml` runs on every push and pull request, in two jobs:

- **Backend:** a `pgvector/pgvector:0.8.7-pg18-bookworm` service container (the same image as `compose.yaml`), Python 3.12, a non-editable install (so a missing package in `pyproject.toml` would fail here), `alembic upgrade head` on the empty database, `nitobei db-check` and `nitobei topics` as a smoke test, then the full suite with `RUN_POSTGRES_TESTS=1`.
- **Frontend:** Node 24, `npm ci`, tests, lint, build.

Tests never touch the network, so CI needs no secrets; the database password in the workflow belongs to a throwaway service container. I ran the backend job's steps locally against a fresh container on another port, with a fresh venv and no `.env`: migrations to head, the seeded topics printed, 176 passed.

Found while writing the README: reusing a collect recorded by the first version (before per-day paging) crashed the CLI output, because that detail has no `segments`. The day count is now left out for such rows, with a test.

The README (both languages) now leads with the daily collection: what it does, an example run, the design rules, a "run a collection" step, the tables involved, CI, and the milestone 1 checklist. The manual document library is kept as its own section.

## Still open

- The weekly picks topic has no keywords, so each Friday will pull a few thousand papers (about two minutes). That is fine overnight, but ranking (milestone 2) or a few keywords will be needed before they can become a digest.

## Next

Task 5, the model adapter (DeepSeek / OpenAI through the OpenAI-compatible API) with structured output and citation checks, then a summarise step, digest rows and the `digest.ready` outbox event.
