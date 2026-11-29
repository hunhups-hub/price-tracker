"""จุดเริ่มรันโปรแกรม: py main.py [--url ...] [--max-pages N] [--delay S] [--output file.xlsx]"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

from price_tracker.compare import find_changes
from price_tracker.config import PLACEHOLDER_CONTACT, Config, ConfigError, load_config
from price_tracker.fetcher import Fetcher
from price_tracker.scraper import crawl
from price_tracker.writer import (
    ReportFileError,
    check_writable,
    last_run,
    latest_per_url,
    load_history,
    to_frame,
    write_report,
)

log = logging.getLogger("price_tracker")
DEFAULT_CONFIG = Path(__file__).resolve().parent / "config.toml"


class RunError(Exception):
    """รันต่อไม่ได้ ข้อความเป็นภาษาไทยไว้แสดงผู้ใช้"""


@dataclass
class RunSummary:
    products: int
    changes: int
    issues: int
    first_run: bool
    output: Path


def run(config: Config, fetcher, now: datetime | None = None) -> RunSummary:
    now = now or datetime.now()
    scraped_at = now.strftime("%Y-%m-%d %H:%M:%S")
    output = Path(config.output)

    # เช็กไฟล์ผลลัพธ์ก่อน จะได้ไม่เสียเวลาดึงแล้วเขียนไม่ได้
    check_writable(output)
    history = load_history(output)
    previous = last_run(history)

    products, issues = crawl(fetcher, config.url, config.max_pages)
    if not products:
        reasons = "; ".join(i.reason for i in issues) or "ไม่พบสินค้า"
        raise RunError(f"ไม่ได้ข้อมูลสินค้าเลย จึงไม่บันทึกไฟล์ ({reasons})")

    current = to_frame(products, scraped_at)
    # เทียบกับราคาล่าสุดของแต่ละสินค้า ไม่ใช่แค่รอบล่าสุด (รอบที่ดึงไม่ครบจะไม่ทำให้เทียบพลาด)
    changes = find_changes(latest_per_url(history), current)
    previous_at = str(previous["scraped_at"].iloc[0]) if len(previous) else None
    # รอบแรกประวัติว่าง ใช้ current ตรง ๆ จะได้ไม่เสีย dtype ของราคา
    all_history = current if history.empty else pd.concat([history, current], ignore_index=True)

    write_report(output, current, all_history, changes, issues, previous_at)
    return RunSummary(
        products=len(current),
        changes=len(changes),
        issues=len(issues),
        first_run=previous_at is None,
        output=output,
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="ดึงราคาสินค้าจากเว็บ บันทึกลง Excel และเทียบราคารอบก่อน")
    p.add_argument("--config", type=Path, help="ไฟล์ config (ค่าเริ่มต้น: config.toml)")
    p.add_argument("--url", help="หน้าเริ่มต้นที่จะดึง")
    p.add_argument("--max-pages", type=int, dest="max_pages", help="จำนวนหน้าสูงสุด")
    p.add_argument("--delay", type=float, dest="delay_seconds", help="วินาทีที่รอระหว่างคำขอ")
    p.add_argument("--output", help="ชื่อไฟล์ .xlsx ที่จะบันทึก")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    args = build_parser().parse_args(argv)
    config_path = args.config or (DEFAULT_CONFIG if DEFAULT_CONFIG.exists() else None)
    overrides = {
        "url": args.url,
        "max_pages": args.max_pages,
        "delay_seconds": args.delay_seconds,
        "output": args.output,
    }

    try:
        config = load_config(config_path, overrides)
        if PLACEHOLDER_CONTACT in config.user_agent:
            log.warning("เตือน: User-Agent ยังเป็นค่าตัวอย่าง ใส่ช่องทางติดต่อจริงใน config.toml")
        fetcher = Fetcher(
            user_agent=config.user_agent,
            delay_seconds=config.delay_seconds,
            timeout_seconds=config.timeout_seconds,
            max_retries=config.max_retries,
        )
        summary = run(config, fetcher)
    except (ConfigError, ReportFileError, RunError) as exc:
        log.error("เกิดปัญหา: %s", exc)
        return 1
    except OSError as exc:
        # เช่น ดิสก์เต็ม หรือไม่มีสิทธิ์เขียนโฟลเดอร์ แจ้งเป็นข้อความแทน traceback
        log.error("เกิดปัญหากับไฟล์หรือดิสก์: %s", exc)
        return 1

    log.info("")
    log.info("เสร็จแล้ว: ดึงได้ %d สินค้า บันทึกที่ %s", summary.products, summary.output)
    if summary.first_run:
        log.info("รอบแรก ยังไม่มีข้อมูลเก่าให้เทียบ รันอีกครั้งเพื่อดูราคาที่เปลี่ยน")
    else:
        log.info("ราคาที่เปลี่ยนจากรอบก่อน: %d รายการ", summary.changes)
    if summary.issues:
        log.info("มีปัญหา %d จุด ดู sheet 'ปัญหาที่พบ'", summary.issues)
    return 0


if __name__ == "__main__":
    sys.exit(main())
