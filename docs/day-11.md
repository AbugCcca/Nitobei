# Day 11 — arXiv client and polite HTTP

## Goal

Task 4 of milestone 1: an arXiv client the daily pipeline can rely on. It must respect arXiv's terms of use, turn every form of arXiv reference into one stable ID, parse the API's Atom feed, and be fully testable without the network. Nothing is written to the database yet; that is the collect step of `nitobei run daily`.

## Dependencies

| Package | Version | License | Why |
| --- | --- | --- | --- |
| feedparser | 6.0.14 | BSD-2-Clause | De facto Atom/RSS parser; RSS sources will reuse it |
| feedparser-sgmllib | 2.1.0 | PSF-2.0 | Required by feedparser |
| respx | 0.23.1 | BSD-3-Clause | Mocks httpx in tests |

All are compatible with Nitobei's MIT license. They are pinned in `backend/requirements.txt`; `pyproject.toml` lists feedparser as a direct dependency and respx under the `dev` extra. The `arxiv` package on PyPI was deliberately not used: its rate limiting cannot be shared with other sources.

## Polite HTTP (`nitobei/collect/http.py`)

arXiv's [terms of use](https://info.arxiv.org/help/api/tou.html) ask for at most one request every three seconds over a single connection. Rather than solving that only for arXiv, every source goes through one layer:

- **One rate limiter per host, shared across the process.** `export.arxiv.org` gets 3 seconds; other hosts default to 1 second.
- **The interval counts from the end of the previous request.** A slow 10-second response does not let the next request start immediately.
- **One request in flight per host.** The limiter holds its lock for the whole request, and the httpx client allows one connection.
- **Identifying User-Agent:** `Nitobei/<version> (+https://github.com/AbugCcca/Nitobei)`. No personal email address is sent.
- **Retries:** connection errors, timeouts, 429 and 5xx are retried 3 times with growing back-off (5 s, 10 s, 15 s), each attempt waiting for the limiter again. Other 4xx responses are returned immediately for the caller to judge.

## arXiv (`nitobei/collect/arxiv.py`)

**ID normalisation.** `normalize_arxiv_id` accepts bare IDs, `arXiv:` prefixes and abs/pdf URLs, and returns the ID without its version plus the version number. It handles both formats: new style (`2611.34938v2`, four or five digits after the dot) and pre-2007 old style (`hep-th/9901001v3`, `math.GT/0309136`). Anything else raises an error instead of being guessed. The unversioned ID is what `items.arxiv_id` stores, and `arxiv:<id>` is the canonical key.

**Queries.** `build_search_query` builds `(cat:cs.CL OR cat:cs.LG) AND (all:"keyword" …)` from a topic's categories and optional keywords. Categories are validated so a topic edited in the web UI cannot inject query syntax.

**Parsing.** `parse_feed` returns papers with cleaned titles and abstracts (arXiv wraps them across indented lines), authors, timezone-aware submission and update times, primary and cross-list categories, abs and PDF links, DOI, comment and journal reference. arXiv reports query errors as HTTP 400 with an Atom entry titled "Error"; that becomes an `ArxivError` carrying arXiv's message. An HTML error page or empty body is rejected as "not an arXiv API feed".

**Recent papers.** `ArxivClient.recent(categories, since)` pages through results sorted by submission date, newest first. It stops at the first page that reaches back past `since`, an empty page, the end of the results, or the `limit`. Writing the tests showed one more case: if arXiv returned a page of papers already seen, the loop would keep paging to the end of the results, possibly hundreds of rate-limited requests. It now stops as soon as a page adds nothing new.

## `nitobei arxiv-preview`

```bash
nitobei arxiv-preview llm --days 3 --limit 8
nitobei arxiv-preview embodied-ai --keywords
```

This reads a topic from the database, asks arXiv for its recent papers, and prints them. It is read-only and the only command that uses the network. The first real run returned the 8 newest LLM-topic papers in under 2 seconds. Several were only loosely related, such as a networking paper cross-listed in cs.LG. That is expected: categories are a wide net, and narrowing happens in the filter-and-rank step.

## Tests without the network

The saved samples in `backend/tests/fixtures/arxiv/` are three real responses downloaded on 2026-11-28, 4 seconds apart: the newest cs.CL papers, an old-style ID with DOI and journal reference, and an invalid-ID error (HTTP 400). Paging is tested with generated feeds.

- The rate limiter is tested with a fake clock, so no test waits 3 seconds. A threaded test checks that only one request is ever in flight.
- HTTP is mocked with respx (`assert_all_mocked=True`).
- A new autouse fixture in `conftest.py` makes any non-local socket connection fail the test, and a test proves the guard is active. "Tests don't use the network" is now enforced, not just intended.
- `arxiv-preview` is tested against a migrated test database with the arXiv client replaced.

Result: **143 passed** with PostgreSQL (56 new); `make check` passes (100 passed, 43 skipped, frontend 19 passed); a clean install from `requirements.txt` passes.

## Next

Task 5: the model adapter (DeepSeek and OpenAI through the OpenAI-compatible API) with structured output and citation checks. After that, `nitobei run daily` ties the plan, collect and summarise steps together and starts writing `items` and `item_sightings`.
