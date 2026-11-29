from pathlib import Path

from price_tracker.parser import parse_listing

FIXTURES = Path(__file__).parent / "fixtures"
PAGE1_URL = "https://books.toscrape.com/"
PAGE2_URL = "https://books.toscrape.com/catalogue/page-2.html"


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_parses_name_price_stock_and_absolute_url():
    result = parse_listing(read("listing_page1.html"), PAGE1_URL)

    assert [p.name for p in result.products] == [
        "A Light in the Attic",  # ใช้ title เต็ม ไม่ใช่ข้อความที่ถูกตัด
        "Tipping the Velvet",
        "Soumission",
    ]
    assert [p.price for p in result.products] == [51.77, 53.74, 50.10]
    assert [p.stock for p in result.products] == ["In stock", "In stock", "Out of stock"]
    assert result.products[0].url == (
        "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"
    )
    assert result.skipped == []


def test_finds_next_page_url():
    result = parse_listing(read("listing_page1.html"), PAGE1_URL)
    assert result.next_url == "https://books.toscrape.com/catalogue/page-2.html"


def test_last_page_has_no_next_and_relative_links_resolve():
    result = parse_listing(read("listing_page2.html"), PAGE2_URL)

    assert result.next_url is None
    assert result.products[0].url == "https://books.toscrape.com/catalogue/sharp-objects_997/index.html"


def test_bad_products_are_skipped_not_fatal():
    result = parse_listing(read("listing_broken.html"), PAGE1_URL)

    assert [p.name for p in result.products] == ["Good Book"]
    assert len(result.skipped) == 2
    assert "No Price Book" in result.skipped[0]


def test_garbled_currency_symbol_still_parses():
    html = (
        '<article class="product_pod"><h3><a href="a/" title="X">X</a></h3>'
        '<p class="price_color">Â£1,234.50</p></article>'
    )
    result = parse_listing(html, PAGE1_URL)
    assert result.products[0].price == 1234.50
    assert result.products[0].stock == "ไม่ทราบ"


def test_page_without_products_returns_empty():
    result = parse_listing("<html><body><p>nothing</p></body></html>", PAGE1_URL)
    assert result.products == []
    assert result.next_url is None
