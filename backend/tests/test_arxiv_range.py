"""Submission-date ranges in arXiv queries (used by `nitobei run daily`)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from nitobei.collect.arxiv import (
    ArxivClient, ArxivPage, ArxivPaper, IncompleteResults, RangeTooLarge, build_search_query,
)

SINCE = datetime(2026, 11, 28, 10, 41, tzinfo=UTC)
UNTIL = datetime(2026, 11, 30, 10, 41, tzinfo=UTC)


def test_range_is_added_in_gmt_minutes():
    new_york = timezone(timedelta(hours=-5))
    query = build_search_query(["cs.CL"], ["agent"], (SINCE, UNTIL.astimezone(new_york)))
    assert query == '(cat:cs.CL) AND (all:"agent") AND submittedDate:[202611281041 TO 202611301041]'


@pytest.mark.parametrize("submitted", [
    (SINCE.replace(tzinfo=None), UNTIL),
    (UNTIL, SINCE),
])
def test_bad_ranges_are_rejected(submitted):
    with pytest.raises(ValueError):
        build_search_query(["cs.CL"], (), submitted)


def _paper(arxiv_id, published):
    return ArxivPaper(
        arxiv_id=arxiv_id, version=1, title="t", authors=(), abstract="",
        published=published, updated=published, primary_category="cs.CL",
        categories=("cs.CL",), abs_url=f"https://arxiv.org/abs/{arxiv_id}", pdf_url=None,
        doi=None, comment=None, journal_ref=None,
    )


class OnePage(ArxivClient):
    def __init__(self, papers):
        self.papers = papers
        self.queries = []

    def search(self, query, *, start=0, max_results=100, sort_by="submittedDate"):
        self.queries.append(query)
        return ArxivPage(total_results=len(self.papers), start_index=0, papers=tuple(self.papers))


def test_recent_with_until_queries_and_filters_the_range():
    client = OnePage([
        _paper("2611.00003", UNTIL),  # the range end is exclusive
        _paper("2611.00002", UNTIL - timedelta(minutes=1)),
        _paper("2611.00001", SINCE),
    ])
    papers = client.recent(["cs.CL"], SINCE, until=UNTIL)
    assert [p.arxiv_id for p in papers] == ["2611.00002", "2611.00001"]
    assert client.queries[0].endswith("submittedDate:[202611281041 TO 202611301041]")


def test_recent_without_until_keeps_the_old_query():
    client = OnePage([])
    client.recent(["cs.CL"], SINCE)
    assert "submittedDate" not in client.queries[0]


# fetch_range: every paper in the range, or an error


class Pages(ArxivClient):
    """Serves `pages` in order (a list of paper lists) with a fixed reported total."""

    def __init__(self, total, pages):
        self.total = total
        self.pages = list(pages)
        self.starts = []

    def search(self, query, *, start=0, max_results=100, sort_by="submittedDate"):
        self.starts.append(start)
        papers = self.pages.pop(0) if self.pages else []
        return ArxivPage(total_results=self.total, start_index=start, papers=tuple(papers))


def _many(first, count, published=SINCE):
    return [_paper(f"2611.{n:05d}", published) for n in range(first, first + count)]


def test_fetch_range_pages_until_the_reported_total():
    client = Pages(250, [_many(1, 100), _many(101, 100), _many(201, 50)])
    result = client.fetch_range(["cs.CL"], SINCE, UNTIL, max_papers=1000)
    assert result.total == 250 and len(result.papers) == 250
    assert client.starts == [0, 100, 200]


def test_fetch_range_refuses_an_oversized_range_after_one_request():
    client = Pages(3500, [_many(1, 100)])
    with pytest.raises(RangeTooLarge, match="3500 papers .* exceed the limit of 3000"):
        client.fetch_range(["cs.CL"], SINCE, UNTIL, max_papers=3000)
    assert client.starts == [0]


def test_fetch_range_reports_missing_results():
    # Second page never arrives (arXiv sometimes returns empty pages).
    client = Pages(150, [_many(1, 100)])
    with pytest.raises(IncompleteResults, match="returned 100 of 150"):
        client.fetch_range(["cs.CL"], SINCE, UNTIL, max_papers=1000, empty_page_retries=2)
    assert client.starts == [0, 100, 100, 100]  # one try plus two retries


def test_fetch_range_retries_an_empty_page():
    client = Pages(150, [_many(1, 100), [], _many(101, 50)])
    result = client.fetch_range(["cs.CL"], SINCE, UNTIL, max_papers=1000)
    assert len(result.papers) == 150


def test_fetch_range_keeps_the_range_half_open():
    edge = [_paper("2611.00001", UNTIL), _paper("2611.00002", SINCE)]
    result = Pages(2, [edge]).fetch_range(["cs.CL"], SINCE, UNTIL, max_papers=10)
    assert [p.arxiv_id for p in result.papers] == ["2611.00002"]
    assert result.total == 2


def test_fetch_range_with_no_results():
    result = Pages(0, []).fetch_range(["cs.CL"], SINCE, UNTIL, max_papers=10)
    assert result.papers == [] and result.total == 0
