import pytest
import requests

from price_tracker.fetcher import Fetcher, FetchError, RobotsBlocked

ROBOTS = "https://shop.test/robots.txt"
PAGE = "https://shop.test/page-1.html"
UA = "test-bot/1.0 (contact: test@example.com)"


class FakeResponse:
    def __init__(self, status_code=200, text="", headers=None, url=None):
        self.status_code = status_code
        self.content = text.encode("utf-8")
        self.headers = headers or {}
        if url is not None:
            self.url = url


class FakeSession:
    """session ปลอม: ตอบตามที่กำหนดไว้ ไม่ยิงเน็ตจริง

    routes: {url: [ผลลัพธ์1, ผลลัพธ์2, ...]} ผลลัพธ์เป็น FakeResponse หรือ Exception
    ใช้ทีละตัวตามลำดับ ตัวสุดท้ายใช้ซ้ำไปเรื่อย ๆ
    """

    def __init__(self, routes):
        self.routes = {url: list(outcomes) for url, outcomes in routes.items()}
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "timeout": timeout})
        outcomes = self.routes[url]
        outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def count(self, url):
        return sum(1 for c in self.calls if c["url"] == url)


def make(routes, **kwargs):
    routes = {ROBOTS: [FakeResponse(200, "User-agent: *\nAllow: /")], **routes}
    session = FakeSession(routes)
    sleeps = []
    options = dict(delay_seconds=0, retry_wait_seconds=2.0, max_retries=3)
    options.update(kwargs)
    fetcher = Fetcher(UA, session=session, sleep=sleeps.append, **options)
    return fetcher, session, sleeps


def test_returns_html_and_identifies_itself():
    fetcher, session, _ = make({PAGE: [FakeResponse(200, "<p>สวัสดี £5</p>")]})

    assert fetcher.get(PAGE) == "<p>สวัสดี £5</p>"
    assert all(c["headers"] == {"User-Agent": UA} for c in session.calls)
    assert all(c["timeout"] == 15.0 for c in session.calls)


def test_waits_between_requests_but_not_before_the_first():
    other = "https://shop.test/page-2.html"
    fetcher, _, sleeps = make(
        {PAGE: [FakeResponse(200, "a")], other: [FakeResponse(200, "b")]},
        delay_seconds=1.5,
    )

    fetcher.get(PAGE)  # robots.txt ไปก่อน (คำขอแรก ไม่รอ) แล้วหน้าเว็บรอ 1.5
    assert sleeps == [1.5]
    fetcher.get(other)
    assert sleeps == [1.5, 1.5]


@pytest.mark.parametrize("error", [requests.ConnectionError("down"), requests.Timeout("slow")])
def test_retries_network_errors_then_succeeds(error):
    fetcher, session, sleeps = make({PAGE: [error, error, FakeResponse(200, "ok")]})

    assert fetcher.get(PAGE) == "ok"
    assert session.count(PAGE) == 3
    assert sleeps == [2.0, 4.0]  # รอนานขึ้นทุกครั้งที่ลองใหม่


def test_gives_up_after_max_retries_without_crashing_the_caller():
    fetcher, session, _ = make({PAGE: [requests.ConnectionError("down")]}, max_retries=3)

    with pytest.raises(FetchError, match="4 ครั้ง"):
        fetcher.get(PAGE)
    assert session.count(PAGE) == 4  # ครั้งแรก + ลองใหม่ 3 ครั้ง


def test_retries_server_errors_and_rate_limit():
    fetcher, session, _ = make(
        {PAGE: [FakeResponse(503), FakeResponse(429), FakeResponse(200, "ok")]}
    )

    assert fetcher.get(PAGE) == "ok"
    assert session.count(PAGE) == 3


def test_retry_after_header_sets_the_wait_and_is_capped():
    fetcher, _, sleeps = make(
        {
            PAGE: [
                FakeResponse(429, headers={"Retry-After": "7"}),
                FakeResponse(429, headers={"Retry-After": "9999"}),
                FakeResponse(503, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
                FakeResponse(200, "ok"),
            ]
        }
    )

    assert fetcher.get(PAGE) == "ok"
    assert sleeps == [7.0, 60.0, 6.0]  # วันที่ใช้ไม่ได้ จึงกลับไปใช้ 2.0 * ครั้งที่ 3


def test_redirect_to_a_disallowed_url_is_blocked():
    elsewhere = "https://other.test/secret/x.html"
    fetcher, _, _ = make(
        {
            PAGE: [FakeResponse(200, "secret", url=elsewhere)],
            "https://other.test/robots.txt": [
                FakeResponse(200, "User-agent: *\nDisallow: /secret/")
            ],
        }
    )

    with pytest.raises(RobotsBlocked):
        fetcher.get(PAGE)


def test_redirect_to_an_allowed_url_works():
    elsewhere = "https://other.test/ok.html"
    fetcher, _, _ = make(
        {
            PAGE: [FakeResponse(200, "fine", url=elsewhere)],
            "https://other.test/robots.txt": [FakeResponse(404)],
        }
    )

    assert fetcher.get(PAGE) == "fine"


def test_404_is_not_retried():
    fetcher, session, sleeps = make({PAGE: [FakeResponse(404)]})

    with pytest.raises(FetchError, match="404"):
        fetcher.get(PAGE)
    assert session.count(PAGE) == 1
    assert sleeps == []


def test_zero_retries_means_single_attempt():
    fetcher, session, _ = make({PAGE: [requests.ConnectionError("down")]}, max_retries=0)

    with pytest.raises(FetchError):
        fetcher.get(PAGE)
    assert session.count(PAGE) == 1


def test_robots_disallow_blocks_without_requesting_the_page():
    blocked = "https://shop.test/private/secret.html"
    fetcher, session, _ = make(
        {
            ROBOTS: [FakeResponse(200, "User-agent: *\nDisallow: /private/")],
            blocked: [FakeResponse(200, "secret")],
            PAGE: [FakeResponse(200, "ok")],
        }
    )

    with pytest.raises(RobotsBlocked):
        fetcher.get(blocked)
    assert session.count(blocked) == 0
    assert fetcher.get(PAGE) == "ok"  # หน้าที่ไม่ถูกห้ามยังดึงได้


def test_robots_is_fetched_only_once_per_site():
    other = "https://shop.test/page-2.html"
    fetcher, session, _ = make({PAGE: [FakeResponse(200, "a")], other: [FakeResponse(200, "b")]})

    fetcher.get(PAGE)
    fetcher.get(other)
    assert session.count(ROBOTS) == 1


def test_missing_robots_txt_means_allowed():
    fetcher, _, _ = make({ROBOTS: [FakeResponse(404)], PAGE: [FakeResponse(200, "ok")]})
    assert fetcher.get(PAGE) == "ok"


@pytest.mark.parametrize("status", [401, 403])
def test_forbidden_robots_txt_blocks_everything(status):
    fetcher, session, _ = make({ROBOTS: [FakeResponse(status)], PAGE: [FakeResponse(200, "ok")]})

    with pytest.raises(RobotsBlocked):
        fetcher.get(PAGE)
    assert session.count(PAGE) == 0


def test_unreachable_robots_txt_blocks_to_be_safe():
    fetcher, session, _ = make(
        {ROBOTS: [requests.ConnectionError("down")], PAGE: [FakeResponse(200, "ok")]}
    )

    with pytest.raises(RobotsBlocked):
        fetcher.get(PAGE)
    assert session.count(PAGE) == 0
