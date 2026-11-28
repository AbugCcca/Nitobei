"""Rate limiter and polite client: fake clock, respx-mocked HTTP, no network."""

import threading
import time

import httpx
import pytest
import respx

from nitobei.collect import http
from nitobei.collect.http import FetchError, PoliteClient, RateLimiter, limiter_for


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def fake():
    return FakeClock()


def test_first_request_does_not_wait(fake):
    limiter = RateLimiter(3.0, clock=fake.clock, sleep=fake.sleep)
    with limiter.slot():
        pass
    assert fake.sleeps == []


def test_interval_counts_from_the_end_of_the_previous_request(fake):
    limiter = RateLimiter(3.0, clock=fake.clock, sleep=fake.sleep)
    with limiter.slot():
        fake.now += 2.0  # a slow response
    fake.now += 1.0
    with limiter.slot():
        pass
    assert fake.sleeps == [2.0]


def test_no_wait_once_the_interval_has_passed(fake):
    limiter = RateLimiter(3.0, clock=fake.clock, sleep=fake.sleep)
    with limiter.slot():
        pass
    fake.now += 3.5
    with limiter.slot():
        pass
    assert fake.sleeps == []


def test_failed_request_still_counts(fake):
    limiter = RateLimiter(3.0, clock=fake.clock, sleep=fake.sleep)
    with pytest.raises(RuntimeError):
        with limiter.slot():
            raise RuntimeError("request failed")
    with limiter.slot():  # the lock was released
        pass
    assert fake.sleeps == [3.0]


def test_negative_interval_is_rejected():
    with pytest.raises(ValueError):
        RateLimiter(-1)


def test_only_one_request_in_flight_per_limiter():
    limiter = RateLimiter(0)
    active = 0
    peak = 0
    lock = threading.Lock()

    def request():
        nonlocal active, peak
        with limiter.slot():
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.01)
            with lock:
                active -= 1

    threads = [threading.Thread(target=request) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 1


def test_one_shared_limiter_per_host(monkeypatch):
    monkeypatch.setattr(http, "_limiters", {})
    arxiv = limiter_for("export.arxiv.org")
    assert limiter_for("export.arxiv.org") is arxiv
    assert arxiv.interval == 3.0
    assert limiter_for("huggingface.co").interval == http.DEFAULT_INTERVAL


@pytest.fixture
def client(fake):
    limiter = RateLimiter(0, clock=fake.clock, sleep=fake.sleep)
    with PoliteClient(retries=3, backoff=5.0, limiter_lookup=lambda host: limiter,
                      sleep=fake.sleep) as polite:
        yield polite


@respx.mock(assert_all_mocked=True)
def test_sends_identifying_user_agent(respx_mock, client):
    route = respx_mock.get("https://example.org/feed").respond(200, text="ok")
    assert client.get("https://example.org/feed").text == "ok"
    user_agent = route.calls.last.request.headers["user-agent"]
    assert user_agent == http.USER_AGENT
    assert user_agent.startswith("Nitobei/") and "github.com/AbugCcca/Nitobei" in user_agent


@respx.mock(assert_all_mocked=True)
def test_retries_transient_failures_with_backoff(respx_mock, client, fake):
    respx_mock.get("https://example.org/feed").mock(side_effect=[
        httpx.Response(503),
        httpx.ConnectTimeout("slow"),
        httpx.Response(200, text="ok"),
    ])
    assert client.get("https://example.org/feed").status_code == 200
    assert fake.sleeps == [5.0, 10.0]


@respx.mock(assert_all_mocked=True)
def test_gives_up_after_the_last_retry(respx_mock, client):
    route = respx_mock.get("https://example.org/feed").respond(503)
    with pytest.raises(FetchError, match=r"example.org: HTTP 503 after 4 attempts"):
        client.get("https://example.org/feed")
    assert route.call_count == 4


@respx.mock(assert_all_mocked=True)
def test_client_errors_are_returned_without_retrying(respx_mock, client):
    route = respx_mock.get("https://example.org/feed").respond(404)
    assert client.get("https://example.org/feed").status_code == 404
    assert route.call_count == 1


def test_tests_cannot_reach_the_network():
    # conftest.no_internet blocks non-local sockets; this proves the guard is active.
    with pytest.raises(RuntimeError, match="must not use the network"):
        httpx.get("http://192.0.2.1/", timeout=1)
