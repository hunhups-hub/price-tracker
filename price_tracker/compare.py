"""เทียบราคารอบนี้กับรอบก่อน"""

from __future__ import annotations

import numpy as np
import pandas as pd

CHANGE_COLUMNS = ["name", "old_price", "new_price", "diff", "pct", "url", "previous_at"]


def find_changes(previous: pd.DataFrame, current: pd.DataFrame) -> pd.DataFrame:
    """คืนเฉพาะสินค้าที่ราคาเปลี่ยน เรียงตาม % ที่เปลี่ยนมากสุดก่อน

    ทั้งสองตารางต้องมีคอลัมน์ url, name, price, scraped_at
    จับคู่สินค้าด้วย url เฉพาะสินค้าที่มีทั้งสองรอบ
    """
    if previous.empty or current.empty:
        return pd.DataFrame(columns=CHANGE_COLUMNS)

    old = (
        previous.drop_duplicates("url")[["url", "price", "scraped_at"]]
        .rename(columns={"price": "old_price", "scraped_at": "previous_at"})
    )
    new = current.drop_duplicates("url")[["url", "name", "price"]].rename(
        columns={"price": "new_price"}
    )
    merged = old.merge(new, on="url", how="inner")

    merged["diff"] = (merged["new_price"] - merged["old_price"]).round(2)
    merged = merged[merged["diff"] != 0].copy()
    if merged.empty:
        return pd.DataFrame(columns=CHANGE_COLUMNS)

    merged["pct"] = (merged["diff"] / merged["old_price"] * 100).round(2)
    merged["pct"] = merged["pct"].replace([np.inf, -np.inf], np.nan)
    order = merged["pct"].abs().sort_values(ascending=False).index
    return merged.loc[order, CHANGE_COLUMNS].reset_index(drop=True)
