"""_state.json 与运行状态规则。"""
from __future__ import annotations

from typing import Any, Dict, List

from shared import constants as C

SCHEMA_VERSION = 1
STATE_KEYS = ("schema_version", "last_fetch_at", "retention_days", "people_cursor", "subjects")


def default_state() -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "last_fetch_at": "",
        "retention_days": C.RETENTION_DAYS,
        "people_cursor": 0,
        "subjects": [],
    }


def subject_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for row in rows:
        items = row.get("items")
        count = len(items) if isinstance(items, list) else int(row.get("items_count") or 0)
        out.append(
            {
                "source": str(row.get("source") or ""),
                "key": str(row.get("key") or ""),
                "name": str(row.get("name") or ""),
                "items": count,
                "error": str(row.get("error") or ""),
            }
        )
    return out


def build_state(
    *,
    fetched_at: str,
    retention_days: int,
    people_cursor: int,
    subjects: List[Dict[str, Any]],
) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "last_fetch_at": str(fetched_at or ""),
        "retention_days": int(retention_days),
        "people_cursor": int(people_cursor),
        "subjects": subject_summary(subjects),
    }


def validate_state(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("_state.json 顶层必须是对象")
    for key in STATE_KEYS:
        if key not in data:
            raise ValueError("_state.json 缺少字段：%s" % key)
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("_state.json schema 版本不支持")
    if not isinstance(data.get("subjects"), list):
        raise ValueError("_state.json subjects 必须是数组")
    return data