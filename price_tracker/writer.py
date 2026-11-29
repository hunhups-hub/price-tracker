"""อ่านประวัติราคาจาก .xlsx และเขียนรายงานกลับลงไฟล์"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill

from .models import Issue, Product

SHEET_LATEST = "ราคาล่าสุด"
SHEET_CHANGES = "ราคาที่เปลี่ยน"
SHEET_HISTORY = "ประวัติ"
SHEET_ISSUES = "ปัญหาที่พบ"

HISTORY_COLUMNS = ["scraped_at", "name", "price", "stock", "url"]

# ชื่อคอลัมน์ในโค้ด -> หัวคอลัมน์ใน Excel
HEADERS_HISTORY = {
    "scraped_at": "เวลาที่ดึง",
    "name": "ชื่อสินค้า",
    "price": "ราคา (£)",
    "stock": "สต็อก",
    "url": "ลิงก์",
}
HEADERS_CHANGES = {
    "name": "ชื่อสินค้า",
    "old_price": "ราคาเก่า (£)",
    "new_price": "ราคาใหม่ (£)",
    "diff": "ส่วนต่าง (£)",
    "pct": "เปลี่ยน (%)",
    "url": "ลิงก์",
    "previous_at": "เทียบกับรอบ",
}
HEADERS_ISSUES = {"scraped_at": "เวลา", "where": "หน้า/ลิงก์", "reason": "เหตุผล"}

_HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
_RED = Font(color="C00000")  # ราคาขึ้น
_GREEN = Font(color="2E7D32")  # ราคาลง
_MAX_WIDTH = 60


class ReportFileError(Exception):
    """อ่านหรือเขียนไฟล์ Excel ไม่ได้ ข้อความเป็นภาษาไทยไว้แสดงผู้ใช้"""


def _locked_message(path: Path) -> str:
    return f"เขียนไฟล์ {path} ไม่ได้ ปิดไฟล์นี้ใน Excel ก่อน แล้วรันใหม่"


# ---------- แปลงข้อมูล ----------


def to_frame(products: list[Product], scraped_at: str) -> pd.DataFrame:
    rows = [
        {
            "scraped_at": scraped_at,
            "name": p.name,
            "price": p.price,
            "stock": p.stock,
            "url": p.url,
        }
        for p in products
    ]
    return pd.DataFrame(rows, columns=HISTORY_COLUMNS)


def last_run(history: pd.DataFrame) -> pd.DataFrame:
    """แถวของรอบล่าสุดในประวัติ (รอบ = กลุ่มที่มีเวลาที่ดึงเดียวกัน)"""
    if history.empty:
        return history
    return history[history["scraped_at"] == history["scraped_at"].max()]


# ---------- อ่าน ----------


def check_writable(path: Path) -> None:
    """เช็กก่อนเริ่มดึงว่าไฟล์ไม่ถูก Excel ล็อกอยู่ จะได้ไม่เสียเวลาดึงฟรี"""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            path.open("r+b").close()
        except PermissionError:
            raise ReportFileError(_locked_message(path)) from None


def load_history(path: Path) -> pd.DataFrame:
    """อ่าน sheet ประวัติ ถ้ายังไม่มีไฟล์คืนตารางว่าง"""
    if not path.exists():
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    try:
        df = pd.read_excel(path, sheet_name=SHEET_HISTORY, engine="openpyxl")
    except (ValueError, KeyError, zipfile.BadZipFile, OSError) as exc:
        raise ReportFileError(
            f"อ่านไฟล์ {path} ไม่ได้ ({exc}) ไฟล์อาจเสียหรือถูกเปิดค้างอยู่ "
            "ย้ายหรือเปลี่ยนชื่อไฟล์นี้ก่อน แล้วรันใหม่ เพื่อไม่ให้ประวัติเดิมถูกทับ"
        ) from None

    df = df.rename(columns={th: en for en, th in HEADERS_HISTORY.items()})
    if not set(HISTORY_COLUMNS).issubset(df.columns):
        raise ReportFileError(
            f"sheet '{SHEET_HISTORY}' ใน {path} มีคอลัมน์ไม่ครบ "
            "ย้ายหรือเปลี่ยนชื่อไฟล์นี้ก่อน แล้วรันใหม่"
        )
    # แถวว่างทั้งแถวข้ามได้ (index ยังตรงกับแถวใน Excel: แถว = index + 2)
    df = df[HISTORY_COLUMNS].dropna(how="all").copy()
    df["scraped_at"] = df["scraped_at"].astype(str)
    df["price"] = pd.to_numeric(df["price"], errors="coerce")

    # ห้ามทิ้งแถวที่อ่านไม่ได้เงียบ ๆ เพราะรอบถัดไปจะเขียนทับไฟล์แล้วประวัติหาย
    bad = df[df["price"].isna() | df["url"].isna()]
    if len(bad):
        rows = ", ".join(str(i + 2) for i in bad.index[:10])
        more = " ..." if len(bad) > 10 else ""
        raise ReportFileError(
            f"sheet '{SHEET_HISTORY}' ใน {path} มี {len(bad)} แถวที่ราคาหรือลิงก์อ่านไม่ได้ "
            f"(แถวที่ {rows}{more}) แก้หรือลบแถวเหล่านั้นก่อน แล้วรันใหม่ เพื่อไม่ให้ประวัติหาย"
        )
    return df.reset_index(drop=True)


def latest_per_url(history: pd.DataFrame) -> pd.DataFrame:
    """ราคาล่าสุดของแต่ละสินค้า (ลิงก์) จากทุกรอบ

    ใช้เทียบแทนแค่รอบล่าสุด เพื่อให้รอบที่ดึงไม่ครบไม่ทำให้สินค้าที่หายไปเทียบราคาไม่ได้
    """
    if history.empty:
        return history
    return history.sort_values("scraped_at", kind="stable", ascending=False).drop_duplicates("url")


# ---------- เขียน ----------


def _write_sheet(
    xw: pd.ExcelWriter,
    df: pd.DataFrame,
    sheet: str,
    headers: dict[str, str],
    number_cols: tuple[str, ...] = (),
    note: str | None = None,
) -> None:
    out = df[list(headers)].rename(columns=headers)
    out.to_excel(xw, sheet_name=sheet, index=False)
    ws = xw.sheets[sheet]

    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"
    if len(out):
        ws.auto_filter.ref = ws.dimensions

    for col_idx, (code_name, th_name) in enumerate(headers.items(), start=1):
        letter = ws.cell(row=1, column=col_idx).column_letter
        longest = len(th_name)
        if len(out):
            longest = max(longest, int(out[th_name].astype(str).str.len().max()))
        ws.column_dimensions[letter].width = min(longest + 2, _MAX_WIDTH)
        if code_name in number_cols:
            for row in range(2, ws.max_row + 1):
                ws.cell(row=row, column=col_idx).number_format = "0.00"

    # ข้อความที่ขึ้นต้นด้วย "=" ต้องเป็นข้อความ ไม่ใช่สูตร
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"

    if note and not len(out):
        ws.cell(row=2, column=1, value=note)


def _color_changes(xw: pd.ExcelWriter, changes: pd.DataFrame) -> None:
    ws = xw.sheets[SHEET_CHANGES]
    cols = list(HEADERS_CHANGES)
    diff_col, pct_col = cols.index("diff") + 1, cols.index("pct") + 1
    for row, diff in enumerate(changes["diff"], start=2):
        font = _RED if diff > 0 else _GREEN
        ws.cell(row=row, column=diff_col).font = font
        ws.cell(row=row, column=pct_col).font = font


def write_report(
    path: Path,
    current: pd.DataFrame,
    history: pd.DataFrame,
    changes: pd.DataFrame,
    issues: list[Issue],
    previous_run_at: str | None,
) -> None:
    """เขียนไฟล์ผ่านไฟล์ชั่วคราวก่อน แล้วค่อยแทนที่ไฟล์จริง ถ้าพังกลางทางไฟล์เดิมไม่เสีย"""
    if previous_run_at is None:
        changes_note = "รอบแรก ยังไม่มีข้อมูลรอบก่อนให้เทียบ รันอีกครั้งเพื่อดูราคาที่เปลี่ยน"
    else:
        changes_note = f"ราคาไม่เปลี่ยนจากรอบก่อน ({previous_run_at})"

    scraped_at = str(current["scraped_at"].iloc[0]) if len(current) else ""
    issues_df = pd.DataFrame(
        [{"scraped_at": scraped_at, "where": i.where, "reason": i.reason} for i in issues],
        columns=list(HEADERS_ISSUES),
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.tmp.xlsx")
    try:
        with pd.ExcelWriter(tmp, engine="openpyxl") as xw:
            _write_sheet(xw, current, SHEET_LATEST, HEADERS_HISTORY, ("price",))
            _write_sheet(
                xw, changes, SHEET_CHANGES, HEADERS_CHANGES,
                ("old_price", "new_price", "diff", "pct"), note=changes_note,
            )
            _write_sheet(xw, history, SHEET_HISTORY, HEADERS_HISTORY, ("price",))
            _write_sheet(
                xw, issues_df, SHEET_ISSUES, HEADERS_ISSUES, note="ไม่พบปัญหาในรอบนี้"
            )
            if len(changes):
                _color_changes(xw, changes)
        try:
            os.replace(tmp, path)
        except PermissionError:
            raise ReportFileError(_locked_message(path)) from None
    finally:
        tmp.unlink(missing_ok=True)
