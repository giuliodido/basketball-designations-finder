from designations.demo import DemoSession
from designations.scraper.client import FIPScraper
from designations.scraper.http import USER_AGENT, RateLimiter, ResponseCache, build_session


def test_rate_limiter_spaces_requests():
    now, slept = [100.0], []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(2.0, clock=lambda: now[0], sleep=sleep)
    limiter.wait()
    now[0] += 0.5
    limiter.wait()
    assert slept == [1.5]


def test_session_identifies_itself_and_retries():
    session = build_session()
    retry = session.get_adapter("https://example.invalid").max_retries
    assert session.headers["User-Agent"] == USER_AGENT and "Mozilla" not in USER_AGENT
    assert retry.total == 3 and retry.backoff_factor == 1.0 and 429 in retry.status_forcelist


def test_cache_avoids_a_second_request(tmp_path):
    calls = []

    class Counting(DemoSession):
        def get(self, *args, **kwargs):
            calls.append(1)
            return super().get(*args, **kwargs)

    client = FIPScraper(session=Counting(), cache=ResponseCache(tmp_path, 60))
    first, second = (client.fetch_params({"codice_campionato": "DEMO-C"}, "t")[0] for _ in range(2))
    assert len(calls) == 1 and first == second


def test_expired_cache_entry_is_ignored(tmp_path):
    cache = ResponseCache(tmp_path, -1)
    cache.put("u", "body")
    assert cache.get("u") is None
