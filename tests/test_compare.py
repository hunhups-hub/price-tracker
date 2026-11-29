import pandas as pd

from price_tracker.compare import CHANGE_COLUMNS, find_changes
from price_tracker.writer import HISTORY_COLUMNS


def frame(rows, scraped_at):
    """rows: [(url, name, price)]"""
    return pd.DataFrame(
        [
            {"scraped_at": scraped_at, "name": name, "price": price, "stock": "In stock", "url": url}
            for url, name, price in rows
        ],
        columns=HISTORY_COLUMNS,
    )


OLD = "2026-01-01 10:00:00"
NEW = "2026-01-02 10:00:00"


def test_reports_only_products_whose_price_changed():
    previous = frame([("u1", "A", 10.00), ("u2", "B", 20.00), ("u3", "C", 30.00)], OLD)
    current = frame([("u1", "A", 12.00), ("u2", "B", 20.00), ("u3", "C", 27.00)], NEW)

    changes = find_changes(previous, current)

    assert list(changes.columns) == CHANGE_COLUMNS
    assert set(changes["name"]) == {"A", "C"}
    a = changes[changes["name"] == "A"].iloc[0]
    assert (a.old_price, a.new_price, a["diff"], a.pct) == (10.00, 12.00, 2.00, 20.0)
    assert a.previous_at == OLD
    c = changes[changes["name"] == "C"].iloc[0]
    assert (c["diff"], c.pct) == (-3.00, -10.0)


def test_sorted_by_biggest_percentage_change_first():
    previous = frame([("u1", "Small", 100.0), ("u2", "Big", 10.0)], OLD)
    current = frame([("u1", "Small", 101.0), ("u2", "Big", 5.0)], NEW)

    changes = find_changes(previous, current)

    assert list(changes["name"]) == ["Big", "Small"]


def test_no_changes_returns_empty_frame_with_columns():
    previous = frame([("u1", "A", 10.0)], OLD)
    current = frame([("u1", "A", 10.0)], NEW)

    changes = find_changes(previous, current)

    assert changes.empty
    assert list(changes.columns) == CHANGE_COLUMNS


def test_first_run_has_nothing_to_compare():
    previous = frame([], OLD)
    current = frame([("u1", "A", 10.0)], NEW)

    assert find_changes(previous, current).empty


def test_new_and_removed_products_are_ignored():
    previous = frame([("u1", "A", 10.0), ("gone", "Gone", 5.0)], OLD)
    current = frame([("u1", "A", 10.0), ("fresh", "Fresh", 7.0)], NEW)

    assert find_changes(previous, current).empty


def test_float_noise_is_not_a_change():
    previous = frame([("u1", "A", 0.1 + 0.2)], OLD)
    current = frame([("u1", "A", 0.3)], NEW)

    assert find_changes(previous, current).empty


def test_matches_by_url_even_if_name_changes():
    previous = frame([("u1", "Old name", 10.0)], OLD)
    current = frame([("u1", "New name", 11.0)], NEW)

    changes = find_changes(previous, current)

    assert list(changes["name"]) == ["New name"]
