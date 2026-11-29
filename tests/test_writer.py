import os
import zipfile

import pandas as pd
import pytest
from openpyxl import load_workbook

from price_tracker import writer
from price_tracker.compare import CHANGE_COLUMNS
from price_tracker.models import Issue, Product
from price_tracker.writer import (
    SHEET_CHANGES,
    SHEET_HISTORY,
    SHEET_ISSUES,
    SHEET_LATEST,
    ReportFileError,
    check_writable,
    last_run,
    load_history,
    to_frame,
    write_report,
)

T1 = "2026-01-01 10:00:00"
T2 = "2026-01-02 10:00:00"


def products(*items):
    return [Product(name, price, "In stock", f"https://x.test/{name}") for name, price in items]


def empty_changes():
    return pd.DataFrame(columns=CHANGE_COLUMNS)


def test_all_four_sheets_are_written(tmp_path):
    path = tmp_path / "out.xlsx"
    current = to_frame(products(("A", 10.5)), T1)

    write_report(path, current, current, empty_changes(), [], None)

    wb = load_workbook(path)
    assert wb.sheetnames == [SHEET_LATEST, SHEET_CHANGES, SHEET_HISTORY, SHEET_ISSUES]
    latest = wb[SHEET_LATEST]
    assert [c.value for c in latest[1]] == ["เวลาที่ดึง", "ชื่อสินค้า", "ราคา (£)", "สต็อก", "ลิงก์"]
    assert latest["A2"].value == T1
    assert latest["C2"].value == 10.5


def test_first_run_changes_sheet_explains_why_it_is_empty(tmp_path):
    path = tmp_path / "out.xlsx"
    current = to_frame(products(("A", 10.0)), T1)

    write_report(path, current, current, empty_changes(), [], None)

    assert "รอบแรก" in load_workbook(path)[SHEET_CHANGES]["A2"].value


def test_unchanged_run_mentions_previous_run_time(tmp_path):
    path = tmp_path / "out.xlsx"
    current = to_frame(products(("A", 10.0)), T2)

    write_report(path, current, current, empty_changes(), [], T1)

    assert T1 in load_workbook(path)[SHEET_CHANGES]["A2"].value


def test_changes_and_issues_are_written(tmp_path):
    path = tmp_path / "out.xlsx"
    current = to_frame(products(("A", 12.0)), T2)
    changes = pd.DataFrame(
        [{"name": "A", "old_price": 10.0, "new_price": 12.0, "diff": 2.0, "pct": 20.0,
          "url": "https://x.test/A", "previous_at": T1}],
        columns=CHANGE_COLUMNS,
    )
    issues = [Issue("https://x.test/p3", "โหลดไม่ได้ (HTTP 404)")]

    write_report(path, current, current, changes, issues, T1)

    wb = load_workbook(path)
    row = [c.value for c in wb[SHEET_CHANGES][2]]
    assert row[:5] == ["A", 10.0, 12.0, 2.0, 20.0]
    assert wb[SHEET_ISSUES]["B2"].value == "https://x.test/p3"
    assert wb[SHEET_ISSUES]["C2"].value == "โหลดไม่ได้ (HTTP 404)"


def test_history_roundtrip_and_last_run(tmp_path):
    path = tmp_path / "out.xlsx"
    run1 = to_frame(products(("A", 10.0), ("B", 20.0)), T1)
    write_report(path, run1, run1, empty_changes(), [], None)

    history = load_history(path)
    assert len(history) == 2
    assert history["price"].tolist() == [10.0, 20.0]

    run2 = to_frame(products(("A", 11.0)), T2)
    combined = pd.concat([history, run2], ignore_index=True)
    write_report(path, run2, combined, empty_changes(), [], T1)

    reloaded = load_history(path)
    assert len(reloaded) == 3
    latest = last_run(reloaded)
    assert latest["scraped_at"].unique().tolist() == [T2]
    assert latest["price"].tolist() == [11.0]


def _history_file(tmp_path, rows):
    path = tmp_path / "h.xlsx"
    frame = pd.DataFrame(rows, columns=writer.HISTORY_COLUMNS)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        frame.rename(columns=writer.HEADERS_HISTORY).to_excel(
            xw, sheet_name=SHEET_HISTORY, index=False
        )
    return path


def test_unreadable_history_rows_are_reported_not_dropped(tmp_path):
    path = _history_file(
        tmp_path,
        [
            [T1, "a", 10.0, "In stock", "https://x.test/a"],
            [T1, "b", "oops", "In stock", "https://x.test/b"],
            [T1, "c", 5.0, "In stock", None],
        ],
    )

    with pytest.raises(ReportFileError, match="2 แถว.*3, 4"):
        load_history(path)


def test_fully_blank_history_rows_are_skipped(tmp_path):
    path = _history_file(
        tmp_path,
        [
            [T1, "a", 10.0, "In stock", "https://x.test/a"],
            [None, None, None, None, None],
        ],
    )

    assert len(load_history(path)) == 1


def test_latest_per_url_uses_newest_price_of_each_product():
    history = pd.concat(
        [to_frame(products(("a", 1.0), ("b", 2.0)), T1), to_frame(products(("a", 3.0)), T2)],
        ignore_index=True,
    )

    latest = writer.latest_per_url(history).set_index("name")["price"].to_dict()

    assert latest == {"a": 3.0, "b": 2.0}  # b ไม่อยู่ในรอบ T2 จึงใช้ราคาจาก T1
    assert writer.latest_per_url(history.iloc[0:0]).empty


def test_missing_file_gives_empty_history(tmp_path):
    history = load_history(tmp_path / "nope.xlsx")
    assert history.empty
    assert last_run(history).empty


def test_corrupt_file_is_reported_not_overwritten(tmp_path):
    path = tmp_path / "out.xlsx"
    path.write_bytes(b"this is not an xlsx")

    with pytest.raises(ReportFileError, match="อ่านไฟล์"):
        load_history(path)
    assert path.read_bytes() == b"this is not an xlsx"


def test_workbook_without_history_sheet_is_reported(tmp_path):
    path = tmp_path / "other.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, sheet_name="Other", index=False)

    with pytest.raises(ReportFileError):
        load_history(path)


def test_zip_without_workbook_is_reported(tmp_path):
    path = tmp_path / "out.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("hello.txt", "hi")

    with pytest.raises(ReportFileError):
        load_history(path)


def test_locked_target_file_gives_clear_error_and_keeps_old_file(tmp_path, monkeypatch):
    path = tmp_path / "out.xlsx"
    current = to_frame(products(("A", 10.0)), T1)
    write_report(path, current, current, empty_changes(), [], None)
    before = path.read_bytes()

    def locked(src, dst):
        raise PermissionError("locked by Excel")

    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(ReportFileError, match="ปิดไฟล์"):
        write_report(path, current, current, empty_changes(), [], None)

    assert path.read_bytes() == before
    assert not (tmp_path / "out.tmp.xlsx").exists()


def test_check_writable_detects_locked_file(tmp_path, monkeypatch):
    path = tmp_path / "out.xlsx"
    path.write_bytes(b"x")
    real_open = type(path).open

    def locked_open(self, *args, **kwargs):
        if self == path:
            raise PermissionError("locked")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(type(path), "open", locked_open)
    with pytest.raises(ReportFileError, match="ปิดไฟล์"):
        check_writable(path)


def test_name_starting_with_equals_is_stored_as_text_not_formula(tmp_path):
    path = tmp_path / "out.xlsx"
    current = to_frame(products(("=1+1", 5.0)), T1)

    write_report(path, current, current, empty_changes(), [], None)

    cell = load_workbook(path)[SHEET_LATEST]["B2"]
    assert cell.data_type == "s"
    assert cell.value == "=1+1"


def test_writer_module_has_no_leftover_temp_file(tmp_path):
    path = tmp_path / "out.xlsx"
    current = to_frame(products(("A", 1.0)), T1)

    write_report(path, current, current, empty_changes(), [], None)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.xlsx"]
    assert writer.SHEET_LATEST == "ราคาล่าสุด"
