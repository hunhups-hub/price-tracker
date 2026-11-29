"""ทดสอบทั้งสายงาน ด้วย fetcher ปลอมที่ตอบจาก HTML ในไฟล์ ไม่ยิงเว็บจริง"""

from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

import main as app
from price_tracker.config import Config
from price_tracker.fetcher import FetchError
from price_tracker.scraper import crawl
from price_tracker.writer import SHEET_CHANGES, SHEET_HISTORY, SHEET_ISSUES, SHEET_LATEST

FIXTURES = Path(__file__).parent / "fixtures"
START = "https://books.toscrape.com/"
PAGE2 = "https://books.toscrape.com/catalogue/page-2.html"


def read(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFetcher:
    def __init__(self, pages):
        self.pages = dict(pages)
        self.requested = []

    def get(self, url):
        self.requested.append(url)
        page = self.pages.get(url)
        if page is None:
            raise FetchError("โหลดไม่ได้ (HTTP 404)")
        if isinstance(page, Exception):
            raise page
        return page


def normal_site():
    return FakeFetcher({START: read("listing_page1.html"), PAGE2: read("listing_page2.html")})


def config(tmp_path, **kw):
    return Config(output=str(tmp_path / "out.xlsx"), **kw)


# ---------- crawl ----------


def test_crawl_follows_next_links():
    fetcher = normal_site()

    products, issues = crawl(fetcher, START, max_pages=5)

    assert len(products) == 5
    assert issues == []
    assert fetcher.requested == [START, PAGE2]


def test_crawl_respects_max_pages():
    fetcher = normal_site()

    products, _ = crawl(fetcher, START, max_pages=1)

    assert len(products) == 3
    assert fetcher.requested == [START]


def test_crawl_survives_failed_page_and_keeps_earlier_results():
    fetcher = FakeFetcher({START: read("listing_page1.html")})  # หน้า 2 โหลดไม่ได้

    products, issues = crawl(fetcher, START, max_pages=5)

    assert len(products) == 3
    assert len(issues) == 1
    assert issues[0].where == PAGE2
    assert "404" in issues[0].reason


def test_crawl_records_skipped_products_and_empty_pages():
    fetcher = FakeFetcher({START: read("listing_broken.html")})
    products, issues = crawl(fetcher, START, max_pages=2)
    assert len(products) == 1
    assert len(issues) == 2

    fetcher = FakeFetcher({START: "<html></html>"})
    products, issues = crawl(fetcher, START, max_pages=2)
    assert products == []
    assert "ไม่พบสินค้า" in issues[0].reason


def test_crawl_ignores_duplicate_products():
    page = read("listing_page1.html").replace("catalogue/page-2.html", "")  # ไม่มี next
    fetcher = FakeFetcher({START: page + page})  # สินค้าซ้ำกัน

    products, _ = crawl(fetcher, START, max_pages=1)

    assert len(products) == 3


# ---------- run: สองรอบ ----------


def test_first_run_writes_report_without_changes(tmp_path):
    cfg = config(tmp_path)

    summary = app.run(cfg, normal_site(), now=datetime(2026, 1, 1, 10, 0, 0))

    assert summary.products == 5
    assert summary.first_run is True
    assert summary.changes == 0
    wb = load_workbook(cfg.output)
    assert wb[SHEET_LATEST].max_row == 6
    assert wb[SHEET_LATEST]["A2"].value == "2026-01-01 10:00:00"
    assert "รอบแรก" in wb[SHEET_CHANGES]["A2"].value


def test_second_run_lists_changed_prices(tmp_path):
    cfg = config(tmp_path)
    app.run(cfg, normal_site(), now=datetime(2026, 1, 1, 10, 0, 0))

    changed = FakeFetcher(
        {
            START: read("listing_page1.html").replace("£51.77", "£45.00"),  # ถูกลง
            PAGE2: read("listing_page2.html").replace("£22.65", "£25.00"),  # แพงขึ้น
        }
    )
    summary = app.run(cfg, changed, now=datetime(2026, 1, 2, 10, 0, 0))

    assert summary.first_run is False
    assert summary.changes == 2
    wb = load_workbook(cfg.output)
    rows = {r[0].value: [c.value for c in r] for r in wb[SHEET_CHANGES].iter_rows(min_row=2)}
    assert rows["A Light in the Attic"][1:5] == [51.77, 45.0, -6.77, -13.08]
    assert rows["The Requiem Red"][1:5] == [22.65, 25.0, 2.35, 10.38]
    assert rows["A Light in the Attic"][6] == "2026-01-01 10:00:00"
    # ประวัติสะสมทั้งสองรอบ
    assert wb[SHEET_HISTORY].max_row == 11
    assert wb[SHEET_LATEST].max_row == 6


def test_second_run_with_same_prices_has_no_changes(tmp_path):
    cfg = config(tmp_path)
    app.run(cfg, normal_site(), now=datetime(2026, 1, 1, 10, 0, 0))

    summary = app.run(cfg, normal_site(), now=datetime(2026, 1, 2, 10, 0, 0))

    assert summary.changes == 0
    assert "ราคาไม่เปลี่ยน" in load_workbook(cfg.output)[SHEET_CHANGES]["A2"].value


def test_partial_failure_still_saves_and_reports_issue(tmp_path):
    cfg = config(tmp_path)
    fetcher = FakeFetcher({START: read("listing_page1.html")})

    summary = app.run(cfg, fetcher, now=datetime(2026, 1, 1, 10, 0, 0))

    assert summary.products == 3
    assert summary.issues == 1
    assert load_workbook(cfg.output)[SHEET_ISSUES]["B2"].value == PAGE2


def test_total_failure_raises_and_does_not_touch_existing_file(tmp_path):
    cfg = config(tmp_path)
    app.run(cfg, normal_site(), now=datetime(2026, 1, 1, 10, 0, 0))
    before = Path(cfg.output).read_bytes()

    with pytest.raises(app.RunError, match="ไม่ได้ข้อมูล"):
        app.run(cfg, FakeFetcher({}), now=datetime(2026, 1, 2, 10, 0, 0))

    assert Path(cfg.output).read_bytes() == before


def test_previous_run_is_the_latest_one_not_the_first(tmp_path):
    cfg = config(tmp_path)
    app.run(cfg, normal_site(), now=datetime(2026, 1, 1, 10, 0, 0))
    step2 = FakeFetcher(
        {START: read("listing_page1.html").replace("£51.77", "£40.00"), PAGE2: read("listing_page2.html")}
    )
    app.run(cfg, step2, now=datetime(2026, 1, 2, 10, 0, 0))

    # รอบสาม ราคาเท่ารอบสอง ต้องไม่มีอะไรเปลี่ยน (ไม่เทียบกับรอบแรก)
    summary = app.run(cfg, step2, now=datetime(2026, 1, 3, 10, 0, 0))

    assert summary.changes == 0
    history = pd.read_excel(cfg.output, sheet_name=SHEET_HISTORY)
    assert history.iloc[:, 0].nunique() == 3


def test_product_missing_from_partial_run_is_still_compared_later(tmp_path):
    cfg = config(tmp_path)
    app.run(cfg, normal_site(), now=datetime(2026, 1, 1, 10, 0, 0))
    # รอบสองหน้า 2 โหลดไม่ได้ จึงมีแค่สินค้าหน้า 1
    app.run(cfg, FakeFetcher({START: read("listing_page1.html")}), now=datetime(2026, 1, 2, 10, 0, 0))

    # รอบสามครบแล้ว สินค้าหน้า 2 ต้องเทียบกับราคารอบแรกได้
    changed = FakeFetcher(
        {START: read("listing_page1.html"), PAGE2: read("listing_page2.html").replace("£22.65", "£25.00")}
    )
    summary = app.run(cfg, changed, now=datetime(2026, 1, 3, 10, 0, 0))

    assert summary.changes == 1
    rows = {r[0].value: r[6].value for r in load_workbook(cfg.output)[SHEET_CHANGES].iter_rows(min_row=2)}
    assert rows == {"The Requiem Red": "2026-01-01 10:00:00"}


# ---------- command line ----------


def test_main_reports_os_errors_instead_of_traceback(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(app, "run", boom)

    assert app.main(["--output", str(tmp_path / "o.xlsx"), "--config", str(app.DEFAULT_CONFIG)]) == 1


def test_main_returns_error_code_on_bad_config(capsys):
    assert app.main(["--max-pages", "0"]) == 1


def test_main_returns_error_code_when_output_is_corrupt(tmp_path, monkeypatch):
    bad = tmp_path / "out.xlsx"
    bad.write_bytes(b"junk")

    code = app.main(["--output", str(bad), "--config", str(app.DEFAULT_CONFIG)])

    assert code == 1
    assert bad.read_bytes() == b"junk"
