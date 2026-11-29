"""อ่านค่าตั้งต้นจาก config.toml แล้วให้ argument จากบรรทัดคำสั่งทับได้"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path


class ConfigError(Exception):
    """ค่าตั้งค่าผิดหรืออ่านไฟล์ config ไม่ได้ ข้อความเป็นภาษาไทยไว้แสดงผู้ใช้"""


@dataclass(frozen=True)
class Config:
    url: str = "https://books.toscrape.com/"
    max_pages: int = 3
    delay_seconds: float = 1.0
    timeout_seconds: float = 15.0
    max_retries: int = 3
    user_agent: str = (
        "price-tracker-portfolio/1.0 (demo scraper; contact: your-email@example.com)"
    )
    output: str = "price_history.xlsx"


# (หัวข้อใน toml, ชื่อคีย์) -> ชื่อฟิลด์ใน Config
_TOML_KEYS = {
    ("site", "url"): "url",
    ("site", "max_pages"): "max_pages",
    ("request", "delay_seconds"): "delay_seconds",
    ("request", "timeout_seconds"): "timeout_seconds",
    ("request", "max_retries"): "max_retries",
    ("request", "user_agent"): "user_agent",
    ("output", "file"): "output",
}

_TYPES = {f.name: type(f.default) for f in fields(Config)}

PLACEHOLDER_CONTACT = "your-email@example.com"


def _coerce(name: str, value: object) -> object:
    wanted = _TYPES[name]
    try:
        if isinstance(value, bool):
            raise ValueError
        if wanted is int and isinstance(value, float) and not value.is_integer():
            raise ValueError
        return wanted(value)
    except (TypeError, ValueError):
        raise ConfigError(f"ค่า '{name}' ไม่ถูกต้อง: {value!r}") from None


def _validate(cfg: Config) -> None:
    if not cfg.url.lower().startswith(("http://", "https://")):
        raise ConfigError("url ต้องขึ้นต้นด้วย http:// หรือ https://")
    if cfg.max_pages < 1:
        raise ConfigError("max_pages ต้องเป็น 1 ขึ้นไป")
    if not math.isfinite(cfg.delay_seconds) or cfg.delay_seconds < 0:
        raise ConfigError("delay_seconds ต้องเป็นตัวเลขที่ไม่ติดลบ")
    if not math.isfinite(cfg.timeout_seconds) or cfg.timeout_seconds <= 0:
        raise ConfigError("timeout_seconds ต้องเป็นตัวเลขที่มากกว่า 0")
    if not 0 <= cfg.max_retries <= 10:
        raise ConfigError("max_retries ต้องอยู่ระหว่าง 0 ถึง 10")
    if not cfg.user_agent.strip():
        raise ConfigError("user_agent ห้ามว่าง ต้องระบุตัวตนของโปรแกรมให้ชัดเจน")
    if not cfg.output.lower().endswith(".xlsx"):
        raise ConfigError("ไฟล์ผลลัพธ์ต้องลงท้ายด้วย .xlsx")


def load_config(path: Path | None = None, overrides: dict | None = None) -> Config:
    """รวมค่า: ค่าเริ่มต้น < ไฟล์ toml < overrides (ค่า None ถูกข้าม)"""
    values: dict[str, object] = {}

    if path is not None:
        try:
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
        except FileNotFoundError:
            raise ConfigError(f"ไม่พบไฟล์ config: {path}") from None
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"ไฟล์ config อ่านไม่ได้ ({path}): {exc}") from None
        for (section, key), field_name in _TOML_KEYS.items():
            if key in data.get(section, {}):
                values[field_name] = data[section][key]

    for field_name, value in (overrides or {}).items():
        if value is not None:
            values[field_name] = value

    cfg = Config(**{name: _coerce(name, value) for name, value in values.items()})
    _validate(cfg)
    return cfg
