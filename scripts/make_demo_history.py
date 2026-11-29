"""สร้างประวัติ "รอบก่อน" ที่ราคาต่างจากเว็บตอนนี้ เพื่อสาธิต sheet "ราคาที่เปลี่ยน"

เหตุผล: เว็บสาธิต books.toscrape.com ราคาไม่เคยเปลี่ยนจริง รันสองครั้งติดกันจึงไม่เห็นอะไรเปลี่ยน
ใช้สำหรับถ่ายภาพหน้าจอลงพอร์ตเท่านั้น ห้ามใช้กับข้อมูลจริงของลูกค้า

วิธีใช้:
    py main.py                         # รอบที่ 1 ได้ราคาจริงจากเว็บ
    py scripts/make_demo_history.py    # ขยับเวลารอบนั้นไป 1 วันก่อน และแก้ราคาบางรายการ
    py main.py                         # รอบที่ 2 จะเห็นสินค้าที่ราคาเปลี่ยน
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from price_tracker.compare import CHANGE_COLUMNS  # noqa: E402
from price_tracker.writer import last_run, load_history, write_report  # noqa: E402


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", default="price_history.xlsx")
    parser.add_argument("--every", type=int, default=5, help="แก้ราคาทุก ๆ N รายการ")
    args = parser.parse_args()

    path = Path(args.file)
    history = load_history(path)
    if history.empty:
        print("ไม่พบประวัติ รัน py main.py ก่อน 1 รอบ")
        return 1

    run = last_run(history).copy()
    rng = random.Random(42)  # ผลเหมือนเดิมทุกครั้ง
    older = (pd.to_datetime(run["scraped_at"].iloc[0]) - pd.Timedelta(days=1)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    run["scraped_at"] = older
    for idx in run.index[:: args.every]:
        factor = 1 + rng.choice([-1, 1]) * rng.uniform(0.05, 0.20)
        run.loc[idx, "price"] = round(float(run.loc[idx, "price"]) * factor, 2)

    write_report(path, run, run, pd.DataFrame(columns=CHANGE_COLUMNS), [], None)
    print(f"แก้ราคาย้อนหลังแล้ว ({older}) รัน py main.py อีกครั้งเพื่อดูราคาที่เปลี่ยน")
    return 0


if __name__ == "__main__":
    sys.exit(main())
