"""arXiv API client: queries, Atom parsing and arXiv ID normalisation.

API reference: https://info.arxiv.org/help/api/user-manual.html
All requests go through `PoliteClient`, which applies the shared 3-second limiter.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import feedparser

from nitobei.collect.http import PoliteClient

API_URL = "https://export.arxiv.org/api/query"
PAGE_SIZE = 100

# New style since 2007: YYMM.NNNN (to 2014) or YYMM.NNNNN; old style: archive[.SC]/YYMMNNN.
_NEW_ID = r"\d{4}\.\d{4,5}"
_OLD_ID = r"[a-z]+(?:-[a-z]+)*(?:\.[A-Z]{2})?/\d{7}"
_ID_PATTERN = re.compile(rf"(?P<id>{_NEW_ID}|{_OLD_ID})(?:v(?P<version>[1-9]\d*))?")
_URL_PREFIX = re.compile(r"^https?://(?:export\.|www\.)?arxiv\.org/(?:abs|pdf)/", re.IGNORECASE)
_CATEGORY = re.compile(r"^[a-z]+(?:-[a-z]+)*(?:\.[A-Za-z-]+)?$")
_ERROR_ID_PREFIX = "https://arxiv.org/api/errors"


class ArxivError(Exception):
    """The API answered with an error or with something that is not an arXiv feed."""


class RangeTooLarge(ArxivError):
    """A submission range holds more papers than the caller allows."""


class IncompleteResults(ArxivError):
    """arXiv reported more results than it delivered."""


@dataclass(frozen=True)
class RangeResult:
    papers: list["ArxivPaper"]
    total: int  # arXiv's reported total for the query (minute-inclusive range)


def normalize_arxiv_id(raw: str) -> tuple[str, int | None]:
    """Split any arXiv reference into (ID without version, version or None).

    Accepts bare IDs, `arXiv:` prefixes and abs/pdf URLs:
    `https://arxiv.org/abs/2611.01234v2` -> ("2611.01234", 2).
    """
    text = raw.strip()
    text = _URL_PREFIX.sub("", text)
    if text[:6].lower() == "arxiv:":
        text = text[6:]
    text = text.removesuffix(".pdf")
    match = _ID_PATTERN.fullmatch(text)
    if match is None:
        raise ValueError(f"Not an arXiv identifier: {raw!r}")
    version = match.group("version")
    return match.group("id"), int(version) if version else None


def _gmt_minute(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("submitted range must be timezone-aware")
    return moment.astimezone(UTC).strftime("%Y%m%d%H%M")


def build_search_query(
    categories: Iterable[str],
    keywords: Iterable[str] = (),
    submitted: tuple[datetime, datetime] | None = None,
) -> str:
    """`(cat:a OR cat:b) AND (all:"k1" OR all:"k2") AND submittedDate:[… TO …]`.

    Keywords and the submission range (GMT, to the minute) are optional.
    """
    cats = list(dict.fromkeys(categories))
    if not cats:
        raise ValueError("At least one arXiv category is required")
    for cat in cats:
        if not _CATEGORY.fullmatch(cat):
            raise ValueError(f"Not an arXiv category: {cat!r}")
    query = "(" + " OR ".join(f"cat:{cat}" for cat in cats) + ")"
    words = [word.replace('"', "").strip() for word in keywords]
    words = [word for word in dict.fromkeys(words) if word]
    if words:
        query += " AND (" + " OR ".join(f'all:"{word}"' for word in words) + ")"
    if submitted is not None:
        start, end = submitted
        first, last = _gmt_minute(start), _gmt_minute(end)  # rejects naive times first
        if end <= start:
            raise ValueError("submitted range must end after it starts")
        query += f" AND submittedDate:[{first} TO {last}]"
    return query


@dataclass(frozen=True)
class ArxivPaper:
    arxiv_id: str
    version: int | None
    title: str
    authors: tuple[str, ...]
    abstract: str
    published: datetime
    updated: datetime
    primary_category: str | None
    categories: tuple[str, ...]
    abs_url: str
    pdf_url: str | None
    doi: str | None
    comment: str | None
    journal_ref: str | None

    @property
    def canonical_key(self) -> str:
        """The `items.canonical_key` for this paper."""
        return f"arxiv:{self.arxiv_id}"


@dataclass(frozen=True)
class ArxivPage:
    total_results: int
    start_index: int
    papers: tuple[ArxivPaper, ...]


def _clean(text: str | None) -> str:
    # arXiv wraps titles and abstracts across lines with indentation.
    return " ".join((text or "").split())


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _paper(entry: feedparser.FeedParserDict) -> ArxivPaper:
    arxiv_id, version = normalize_arxiv_id(entry.id)
    pdf_url = next(
        (link.href for link in entry.get("links", []) if link.get("title") == "pdf"), None
    )
    primary = entry.get("arxiv_primary_category") or {}
    return ArxivPaper(
        arxiv_id=arxiv_id,
        version=version,
        title=_clean(entry.get("title")),
        authors=tuple(_clean(author.get("name")) for author in entry.get("authors", [])),
        abstract=_clean(entry.get("summary")),
        published=_timestamp(entry.published),
        updated=_timestamp(entry.updated),
        primary_category=primary.get("term"),
        categories=tuple(tag.term for tag in entry.get("tags", [])),
        abs_url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=pdf_url,
        doi=entry.get("arxiv_doi") or None,
        comment=_clean(entry.get("arxiv_comment")) or None,
        journal_ref=_clean(entry.get("arxiv_journal_ref")) or None,
    )


def parse_feed(content: bytes | str) -> ArxivPage:
    """Parse one API response; raises ArxivError for API errors or malformed feeds."""
    feed = feedparser.parse(content)
    meta = feed.get("feed", {})
    for entry in feed.entries:
        if entry.get("id", "").startswith(_ERROR_ID_PREFIX):
            raise ArxivError(f"arXiv API error: {_clean(entry.get('summary')) or 'unknown'}")
    if "opensearch_totalresults" not in meta:
        raise ArxivError("Response is not an arXiv API feed")
    try:
        papers = tuple(_paper(entry) for entry in feed.entries)
        return ArxivPage(
            total_results=int(meta["opensearch_totalresults"]),
            start_index=int(meta.get("opensearch_startindex", 0)),
            papers=papers,
        )
    except (AttributeError, KeyError, ValueError) as error:
        raise ArxivError(f"Unexpected arXiv entry: {error}") from error


class ArxivClient:
    def __init__(self, http: PoliteClient, api_url: str = API_URL):
        self._http = http
        self._api_url = api_url

    def close(self) -> None:
        self._http.close()

    def search(
        self,
        query: str,
        *,
        start: int = 0,
        max_results: int = PAGE_SIZE,
        sort_by: str = "submittedDate",
    ) -> ArxivPage:
        """One page of results, newest first."""
        response = self._http.get(self._api_url, params={
            "search_query": query,
            "start": start,
            "max_results": max_results,
            "sortBy": sort_by,
            "sortOrder": "descending",
        })
        # arXiv reports query errors as HTTP 400 with an Atom error entry.
        if response.status_code not in (200, 400):
            raise ArxivError(f"arXiv API returned HTTP {response.status_code}")
        page = parse_feed(response.content)
        if response.status_code == 400:
            raise ArxivError("arXiv API returned HTTP 400")
        return page

    def recent(
        self,
        categories: Sequence[str],
        since: datetime,
        *,
        keywords: Sequence[str] = (),
        until: datetime | None = None,
        page_size: int = PAGE_SIZE,
        limit: int = 1000,
    ) -> list[ArxivPaper]:
        """Papers first submitted at or after `since` (and before `until`), newest first.

        With `until`, the submission range is part of the query itself, so a past
        day can be collected again. Pages through results sorted by submission date
        and stops at the first page that reaches back past `since`, an empty page,
        the end of results, or `limit` papers.
        """
        if since.tzinfo is None:
            raise ValueError("since must be timezone-aware")
        submitted = (since, until) if until is not None else None
        query = build_search_query(categories, keywords, submitted)
        papers: dict[str, ArxivPaper] = {}
        start = 0
        while len(papers) < limit:
            page = self.search(query, start=start, max_results=page_size)
            seen_before = len(papers)
            for paper in page.papers:
                in_range = paper.published >= since and (until is None or paper.published < until)
                if in_range and len(papers) < limit:
                    papers.setdefault(paper.arxiv_id, paper)
            start += len(page.papers)
            reached_older = any(paper.published < since for paper in page.papers)
            # A page of only already-seen papers means paging is not advancing; stop
            # rather than spend hundreds of rate-limited requests.
            stalled = len(papers) == seen_before
            if not page.papers or reached_older or stalled or start >= page.total_results:
                break
        return list(papers.values())

    def fetch_range(
        self,
        categories: Sequence[str],
        since: datetime,
        until: datetime,
        *,
        keywords: Sequence[str] = (),
        max_papers: int,
        page_size: int = PAGE_SIZE,
        empty_page_retries: int = 2,
    ) -> RangeResult:
        """Every paper first submitted in [since, until), or an error: never a silent part.

        Pages until arXiv's reported total is reached and checks that many entries
        actually arrived. More than `max_papers` in the range is refused up front,
        before spending rate-limited requests on it.
        """
        query = build_search_query(categories, keywords, (since, until))
        papers: dict[str, ArxivPaper] = {}
        total: int | None = None
        received = 0
        empty_retries = empty_page_retries
        while total is None or received < total:
            page = self.search(query, start=received, max_results=page_size)
            if total is None:
                total = page.total_results
                if total > max_papers:
                    raise RangeTooLarge(
                        f"{total} papers submitted {since:%Y-%m-%d %H:%M} .. {until:%Y-%m-%d %H:%M} "
                        f"UTC exceed the limit of {max_papers}; narrow the topic (e.g. keywords)"
                    )
            if not page.papers:
                # arXiv occasionally answers a page with no entries; ask again before
                # concluding the results are incomplete.
                if received >= total or empty_retries == 0:
                    break
                empty_retries -= 1
                continue
            received += len(page.papers)
            for paper in page.papers:
                # The query range is inclusive to the minute; keep [since, until) exactly.
                if since <= paper.published < until:
                    papers.setdefault(paper.arxiv_id, paper)
        if received < total:
            raise IncompleteResults(f"arXiv returned {received} of {total} papers for {query}")
        return RangeResult(papers=list(papers.values()), total=total)
