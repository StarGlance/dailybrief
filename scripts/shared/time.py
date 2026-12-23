"""时间工具（仅标准库）。行为与 v7.0.1 models.py 的时间口径一致。"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

__all__ = [
    "TimeError",
    "now_iso",
    "today_str",
    "parse_iso_strict",
    "safe_timestamp",
    "iso_from_timestamp",
    "local_date_of",
    "shift_date",
    "date_minus_days",
    "time_label",
    "local_tz",
]


class TimeError(ValueError):
    pass


def local_tz():
    return datetime.now().astimezone().tzinfo


def now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def today_str() -> str:
    return datetime.now().astimezone().date().isoformat()


def parse_iso_strict(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise TimeError("时间不能为空")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            raise TimeError("无法解析时间：%s" % text[:40])
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=local_tz())
    return parsed


def safe_timestamp(value: Any) -> int:
    try:
        return int(parse_iso_strict(value).timestamp())
    except Exception:
        return 0


def iso_from_timestamp(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), local_tz()).replace(microsecond=0).isoformat()
        except (ValueError, OSError, OverflowError):
            return ""
    try:
        return parse_iso_strict(str(value)).replace(microsecond=0).isoformat()
    except TimeError:
        return ""


def local_date_of(value: Any) -> str:
    try:
        return parse_iso_strict(value).astimezone().date().isoformat()
    except TimeError:
        return ""


def shift_date(date_str: str, days: int) -> str:
    base = datetime.strptime(date_str, "%Y-%m-%d").date()
    return (base + timedelta(days=int(days))).isoformat()


def date_minus_days(days: int) -> str:
    return (datetime.now().astimezone().date() - timedelta(days=int(days))).isoformat()


def time_label(value: Any, fmt: str = "%m-%d %H:%M") -> str:
    try:
        return parse_iso_strict(value).astimezone().strftime(fmt)
    except TimeError:
        return str(value or "")[:16]