"""arXiv client tests on saved real responses and synthetic feeds; no network.

Fixtures in fixtures/arxiv/ were downloaded from export.arxiv.org on 2026-11-28.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import respx

from nitobei.collect.arxiv import (
    API_URL,
    ArxivClient,
    ArxivError,
    build_search_query,
    normalize_arxiv_id,
    parse_feed,
)
from nitobei.collect.http import PoliteClient, RateLimiter

FIXTURES = Path(__file__).parent / "fixtures" / "arxiv"


def fixture(name):
    return (FIXTURES / name).read_bytes()


@pytest.mark.parametrize(("raw", "expected"), [
    ("2611.34938", ("2611.34938", None)),
    ("2611.34938v1", ("2611.34938", 1)),
    ("2611.01234v12", ("2611.01234", 12)),
    ("0704.0001", ("0704.0001", None)),
    ("arXiv:2611.34938v2", ("2611.34938", 2)),
    ("ARXIV:2611.34938", ("2611.34938", None)),
    ("http://arxiv.org/abs/2611.34938v1", ("2611.34938", 1)),
    ("https://arxiv.org/pdf/2611.34938v3.pdf", ("2611.34938", 3)),
    ("https://export.arxiv.org/abs/hep-th/9901001v3", ("hep-th/9901001", 3)),
    ("hep-th/9901001", ("hep-th/9901001", None)),
    ("math.GT/0309136v1", ("math.GT/0309136", 1)),
    ("cond-mat/9901001", ("cond-mat/9901001", None)),
    ("  2611.34938  ", ("2611.34938", None)),
])
def test_normalize_arxiv_id(raw, expected):
    assert normalize_arxiv_id(raw) == expected


@pytest.mark.parametrize("raw", [
    "", "not-an-id", "2611.123", "2611.123456", "2611.34938v0", "2611.34938v",
    "HEP-TH/9901001", "hep-th/990100", "https://example.org/abs/2611.34938",
])
def test_normalize_rejects_non_ids(raw):
    with pytest.raises(ValueError):
        normalize_arxiv_id(raw)


def test_build_search_query():
    assert build_search_query(["cs.CL", "cs.LG", "cs.CL"]) == "(cat:cs.CL OR cat:cs.LG)"
    assert build_search_query(["cs.RO"], ["robot learning", ' "VLA" ', ""]) == (
        '(cat:cs.RO) AND (all:"robot learning" OR all:"VLA")'
    )
    assert build_search_query(["hep-th"]) == "(cat:hep-th)"


@pytest.mark.parametrize("categories", [[], ["cs.CL OR cat:x"], ["cs.CL)"]])
def test_build_search_query_rejects_bad_categories(categories):
    with pytest.raises(ValueError):
        build_search_query(categories)


def test_parse_recent_feed():
    page = parse_feed(fixture("recent_cs_cl.xml"))
    assert page.total_results == 126426
    assert page.start_index == 0
    assert [paper.arxiv_id for paper in page.papers] == ["2611.34938", "2611.34935", "2611.34928"]
    paper = page.papers[0]
    assert paper.version == 1
    assert paper.canonical_key == "arxiv:2611.34938"
    assert paper.title == "Tokenisation is not in APX"
    assert paper.authors == (
        "Violeta Kastreva", "Philip Whittington", "Dennis Komm", "Tiago Pimentel",
    )
    assert paper.primary_category == "cs.CL"
    assert paper.categories == ("cs.CL", "cs.LG")
    assert paper.published == datetime(2026, 11, 25, 18, 59, 38, tzinfo=UTC)
    assert paper.abs_url == "https://arxiv.org/abs/2611.34938"
    assert paper.pdf_url == "https://arxiv.org/pdf/2611.34938v1"
    for item in page.papers:
        assert "\n" not in item.abstract and "  " not in item.abstract
        assert "\n" not in item.title


def test_parse_old_style_id_with_doi_and_journal():
    (paper,) = parse_feed(fixture("old_style_id.xml")).papers
    assert (paper.arxiv_id, paper.version) == ("hep-th/9901001", 3)
    assert paper.canonical_key == "arxiv:hep-th/9901001"
    assert paper.doi == "10.1143/PTP.101.1155"
    assert paper.journal_ref == "Prog.Theor.Phys.101:1155-1164,1999"
    assert paper.comment.startswith("13 pages")
    assert paper.published < paper.updated


def test_parse_api_error_feed():
    with pytest.raises(ArxivError, match="incorrect id format for not-an-id"):
        parse_feed(fixture("error_bad_id.xml"))


@pytest.mark.parametrize("content", [b"<html>Service unavailable</html>", b"", b"not xml"])
def test_parse_rejects_non_feeds(content):
    with pytest.raises(ArxivError, match="not an arXiv API feed"):
        parse_feed(content)


# Synthetic feeds for paging tests.
def feed(published_days_ago, total, start=0, now=datetime(2026, 11, 28, 12, tzinfo=UTC)):
    entries = []
    for offset, days in enumerate(published_days_ago):
        stamp = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        number = 50000 - start - offset
        entries.append(f"""
  <entry>
    <id>http://arxiv.org/abs/2611.{number}v1</id>
    <title>Paper {number}</title>
    <updated>{stamp}</updated>
    <published>{stamp}</published>
    <summary>Abstract {number}</summary>
    <author><name>Author {number}</name></author>
    <link href="https://arxiv.org/pdf/2611.{number}v1" rel="related" type="application/pdf" title="pdf"/>
    <category term="cs.CL" scheme="http://arxiv.org/schemas/atom"/>
  </entry>""")
    return f"""<?xml version='1.0' encoding='UTF-8'?>
<feed xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns="http://www.w3.org/2005/Atom">
  <opensearch:totalResults>{total}</opensearch:totalResults>
  <opensearch:startIndex>{start}</opensearch:startIndex>
  {''.join(entries)}
</feed>"""


NOW = datetime(2026, 11, 28, 12, tzinfo=UTC)
SINCE = NOW - timedelta(days=2)


@pytest.fixture
def client():
    polite = PoliteClient(limiter_lookup=lambda host: RateLimiter(0), sleep=lambda s: None)
    yield ArxivClient(polite)
    polite.close()


@respx.mock(assert_all_mocked=True)
def test_search_sends_expected_parameters(respx_mock, client):
    route = respx_mock.get(API_URL).respond(200, content=fixture("recent_cs_cl.xml"))
    page = client.search("(cat:cs.CL)", start=200, max_results=50)
    assert len(page.papers) == 3
    params = route.calls.last.request.url.params
    assert dict(params) == {
        "search_query": "(cat:cs.CL)", "start": "200", "max_results": "50",
        "sortBy": "submittedDate", "sortOrder": "descending",
    }


@respx.mock(assert_all_mocked=True)
def test_search_raises_on_api_error_and_unexpected_status(respx_mock, client):
    respx_mock.get(API_URL).respond(400, content=fixture("error_bad_id.xml"))
    with pytest.raises(ArxivError, match="incorrect id format"):
        client.search("x")
    respx_mock.get(API_URL).respond(404, text="Not found")
    with pytest.raises(ArxivError, match="HTTP 404"):
        client.search("x")


@respx.mock(assert_all_mocked=True)
def test_recent_pages_until_older_papers(respx_mock, client):
    route = respx_mock.get(API_URL).mock(side_effect=[
        respx.MockResponse(200, text=feed([0.1, 0.5], total=500, start=0)),
        respx.MockResponse(200, text=feed([1.0, 3.0], total=500, start=2)),
    ])
    papers = client.recent(["cs.CL"], SINCE, page_size=2)
    assert [paper.title for paper in papers] == ["Paper 50000", "Paper 49999", "Paper 49998"]
    assert [call.request.url.params["start"] for call in route.calls] == ["0", "2"]
    assert route.calls[0].request.url.params["search_query"] == "(cat:cs.CL)"


@respx.mock(assert_all_mocked=True)
def test_recent_respects_limit(respx_mock, client):
    route = respx_mock.get(API_URL).mock(side_effect=[
        respx.MockResponse(200, text=feed([0.1, 0.2], total=500, start=0)),
        respx.MockResponse(200, text=feed([0.3, 0.4], total=500, start=2)),
    ])
    papers = client.recent(["cs.CL"], SINCE, page_size=2, limit=3)
    assert [paper.title for paper in papers] == ["Paper 50000", "Paper 49999", "Paper 49998"]
    assert route.call_count == 2


@respx.mock(assert_all_mocked=True)
def test_recent_stops_when_paging_does_not_advance(respx_mock, client):
    # The same page twice (e.g. a stale cache) must not trigger hundreds of requests.
    route = respx_mock.get(API_URL).respond(200, text=feed([0.1, 0.2], total=500))
    assert len(client.recent(["cs.CL"], SINCE, page_size=2)) == 2
    assert route.call_count == 2


@respx.mock(assert_all_mocked=True)
def test_recent_stops_at_end_of_results(respx_mock, client):
    route = respx_mock.get(API_URL).respond(200, text=feed([0.1], total=1))
    assert len(client.recent(["cs.CL"], SINCE)) == 1
    assert route.call_count == 1


@respx.mock(assert_all_mocked=True)
def test_recent_stops_on_empty_page(respx_mock, client):
    route = respx_mock.get(API_URL).respond(200, text=feed([], total=500))
    assert client.recent(["cs.CL"], SINCE) == []
    assert route.call_count == 1


def test_recent_requires_timezone_aware_since(client):
    with pytest.raises(ValueError, match="timezone-aware"):
        client.recent(["cs.CL"], datetime(2026, 11, 26))
