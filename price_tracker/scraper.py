"""เดินดึงหลายหน้าตามลิงก์ "next" โดยไม่ล่มเมื่อหน้าใดหน้าหนึ่งมีปัญหา"""

from __future__ import annotations

import logging

from .fetcher import FetchError
from .models import Issue, Product
from .parser import parse_listing

log = logging.getLogger(__name__)


def crawl(fetcher, start_url: str, max_pages: int) -> tuple[list[Product], list[Issue]]:
    """คืน (สินค้าที่ได้, ปัญหาที่เจอ) ถ้าหน้าโหลดไม่ได้จะหยุด แต่เก็บของที่ได้มาแล้ว"""
    products: list[Product] = []
    issues: list[Issue] = []
    seen_pages: set[str] = set()
    seen_products: set[str] = set()
    url: str | None = start_url

    for page_no in range(1, max_pages + 1):
        if url is None or url in seen_pages:
            break
        seen_pages.add(url)
        log.info("กำลังดึงหน้า %d/%d: %s", page_no, max_pages, url)

        try:
            html = fetcher.get(url)
        except FetchError as exc:
            log.warning("ข้ามหน้านี้: %s", exc)
            # ไม่รู้ลิงก์หน้าถัดไปถ้าหน้านี้อ่านไม่ได้ จึงต้องหยุดเดิน
            issues.append(Issue(url, f"{exc} (หยุดดึงหน้าถัดไป เพราะไม่รู้ลิงก์ต่อ)"))
            break

        result = parse_listing(html, url)
        issues.extend(Issue(url, reason) for reason in result.skipped)
        if not result.products and not result.skipped:
            issues.append(Issue(url, "ไม่พบสินค้าในหน้านี้ โครงหน้าเว็บอาจเปลี่ยน"))

        for product in result.products:
            if product.url not in seen_products:
                seen_products.add(product.url)
                products.append(product)
        url = result.next_url

    return products, issues
