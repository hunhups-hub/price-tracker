"""แปลง HTML หน้ารายการสินค้าให้เป็นข้อมูล (ไม่แตะเน็ต เทสต์ง่าย)"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .models import Product

_PRICE_RE = re.compile(r"\d+(?:\.\d+)?")
# ตัวอักษรควบคุมที่ Excel ไม่รับ
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class ParseResult:
    products: list[Product] = field(default_factory=list)
    next_url: str | None = None
    skipped: list[str] = field(default_factory=list)  # เหตุผลที่ข้ามสินค้า


def _clean(text: str) -> str:
    return " ".join(_CONTROL_RE.sub("", text).split())


def _parse_price(text: str) -> float | None:
    """'£51.77' -> 51.77 (ทนต่อสัญลักษณ์เพี้ยนอย่าง 'Â£51.77')"""
    match = _PRICE_RE.search(text.replace(",", ""))
    return float(match.group()) if match else None


def parse_listing(html: str, page_url: str) -> ParseResult:
    soup = BeautifulSoup(html, "html.parser")
    result = ParseResult()

    for pod in soup.select("article.product_pod"):
        link = pod.select_one("h3 a")
        if link is None or not link.get("href"):
            result.skipped.append("ข้ามสินค้า: ไม่พบลิงก์สินค้า")
            continue

        name = _clean(link.get("title") or link.get_text())
        price_tag = pod.select_one("p.price_color")
        price = _parse_price(price_tag.get_text()) if price_tag else None
        if price is None:
            result.skipped.append(f"ข้ามสินค้า '{name}': อ่านราคาไม่ได้")
            continue

        stock_tag = pod.select_one("p.availability")
        stock = _clean(stock_tag.get_text()) if stock_tag else ""
        result.products.append(
            Product(
                name=name,
                price=price,
                stock=stock or "ไม่ทราบ",
                url=urljoin(page_url, link["href"]),
            )
        )

    next_link = soup.select_one("li.next a")
    if next_link is not None and next_link.get("href"):
        result.next_url = urljoin(page_url, next_link["href"])
    return result
