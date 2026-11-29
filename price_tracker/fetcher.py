"""โหลดหน้าเว็บอย่างสุภาพ: เช็ก robots.txt, หน่วงเวลา, ระบุตัวตน, ลองใหม่เมื่อเน็ตมีปัญหา"""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

log = logging.getLogger(__name__)


MAX_RETRY_AFTER = 60.0  # รอตาม Retry-After ไม่เกินนี้ (วินาที) กันโปรแกรมค้างนาน


def _retry_after_seconds(response) -> float | None:
    """อ่าน header Retry-After ที่เป็นจำนวนวินาที (รูปแบบวันที่ไม่รองรับ คืน None)"""
    headers = getattr(response, "headers", None) or {}
    value = str(headers.get("Retry-After", "")).strip()
    if not value.isdigit():
        return None
    return min(float(value), MAX_RETRY_AFTER)


class FetchError(Exception):
    """โหลดหน้าไม่ได้ (ข้อความเป็นภาษาไทยไว้แสดงผู้ใช้)"""


class RobotsBlocked(FetchError):
    """robots.txt ไม่อนุญาตให้ดึงหน้านี้"""


class Fetcher:
    def __init__(
        self,
        user_agent: str,
        delay_seconds: float = 1.0,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
        retry_wait_seconds: float = 2.0,
        session=None,
        sleep=time.sleep,
    ):
        self.user_agent = user_agent
        self.delay_seconds = delay_seconds
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_wait_seconds = retry_wait_seconds
        self.session = session if session is not None else requests.Session()
        self._sleep = sleep
        self._robots: dict[str, RobotFileParser] = {}
        self._sent_any = False

    # ---- ส่วนที่เรียกใช้จากข้างนอก ----

    def get(self, url: str) -> str:
        """คืน HTML ของหน้า หรือ raise FetchError / RobotsBlocked"""
        if not self._robots_for(url).can_fetch(self.user_agent, url):
            raise RobotsBlocked("robots.txt ของเว็บไม่อนุญาตให้ดึงหน้านี้")
        response = self._request(url)
        # ถ้าเว็บส่งต่อไปที่อื่น (redirect) ต้องเช็ก robots.txt ของปลายทางด้วย
        final_url = getattr(response, "url", None)
        if isinstance(final_url, str) and final_url != url:
            if not self._robots_for(final_url).can_fetch(self.user_agent, final_url):
                raise RobotsBlocked("robots.txt ของเว็บปลายทางไม่อนุญาตให้ดึงหน้านี้")
        if response.status_code != 200:
            raise FetchError(f"โหลดไม่ได้ (HTTP {response.status_code})")
        return response.content.decode("utf-8", errors="replace")

    # ---- ส่วนภายใน ----

    def _send(self, url: str):
        """ส่งคำขอ 1 ครั้ง โดยหน่วงเวลาห่างจากคำขอก่อนหน้า"""
        if self._sent_any and self.delay_seconds > 0:
            self._sleep(self.delay_seconds)
        self._sent_any = True
        return self.session.get(
            url,
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout_seconds,
        )

    def _request(self, url: str):
        """ส่งคำขอพร้อมลองใหม่ได้สูงสุด max_retries ครั้ง

        ลองใหม่เฉพาะเน็ตหลุด/หมดเวลา, HTTP 429 และ 5xx
        สถานะอื่น (เช่น 404) คืนให้ผู้เรียกตัดสินเอง ไม่ลองซ้ำ
        """
        problem = ""
        server_wait = None  # เวลาที่เซิร์ฟเวอร์ขอให้รอ (Retry-After) ถ้ามี
        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                wait = server_wait if server_wait is not None else self.retry_wait_seconds * attempt
                self._sleep(wait)
                log.warning("ลองใหม่ครั้งที่ %d/%d: %s", attempt, self.max_retries, url)
            server_wait = None
            try:
                response = self._send(url)
            except (requests.ConnectionError, requests.Timeout):
                problem = "เชื่อมต่อไม่ได้หรือหมดเวลา"
                continue
            except requests.RequestException as exc:
                raise FetchError(f"คำขอผิดพลาด: {exc}") from exc
            if response.status_code == 429 or response.status_code >= 500:
                problem = f"เซิร์ฟเวอร์ตอบ HTTP {response.status_code}"
                server_wait = _retry_after_seconds(response)
                continue
            return response
        raise FetchError(f"{problem} (ลองทั้งหมด {self.max_retries + 1} ครั้งแล้ว)")

    def _robots_for(self, url: str) -> RobotFileParser:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        return self._robots[origin]

    def _load_robots(self, origin: str) -> RobotFileParser:
        parser = RobotFileParser()
        try:
            response = self._request(f"{origin}/robots.txt")
        except FetchError as exc:
            log.warning("โหลด robots.txt ไม่ได้ (%s) จึงไม่ดึงข้อมูลเพื่อความปลอดภัย", exc)
            parser.disallow_all = True
            return parser

        code = response.status_code
        if code == 200:
            text = response.content.decode("utf-8", errors="replace")
            parser.parse(text.splitlines())
            parser.modified()
        elif code in (401, 403):
            parser.disallow_all = True
        else:
            # ไม่มี robots.txt (เช่น 404) = ไม่มีข้อห้าม
            parser.allow_all = True
        return parser
