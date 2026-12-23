"""快照载荷规则（纯函数，不读写磁盘）。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from domain.errors import RunStaleError
from domain.identity import content_fingerprint
from domain.models import Item

SCHEMA_VERSION = 1
REQUIRED_KEYS = ("schema_version", "source", "subject", "subject_name", "fetched_at", "fingerprint", "items")
ITEM_KEYS = ("id", "source", "native_id", "owner_id", "title", "url", "author", "published_at", "summary", "cover_file")


def _media_basename(value: Any) -> str:
    text = str(value or "").strip().replace("\\", "/")
    if not text:
        return ""
    name = text.rsplit("/", 1)[-1]
    if not name or name in (".", "..") or any(ord(ch) < 32 for ch in name):
        return ""
    if name.startswith("_"):
        return ""
    return name


def normalize_avatar_file(value: Any) -> str:
    name = _media_basename(value)
    return "covers/%s" % name if name else ""


def avatar_file_of(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    return normalize_avatar_file(data.get("avatar_file"))


def normalize_cover_file(value: Any) -> str:
    return _media_basename(value)


def fingerprint_of(items: List[Item]) -> str:
    return content_fingerprint(items)


def build_snapshot_payload(
    source: str,
    key: str,
    subject_name: str,
    items: List[Item],
    fetched_at: str,
    fingerprint: Optional[str] = None,
    avatar_file: str = "",
) -> Dict[str, Any]:
    fp = fingerprint if fingerprint is not None else fingerprint_of(items)
    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "subject": key,
        "subject_name": str(subject_name or ""),
        "fetched_at": str(fetched_at or ""),
        "fingerprint": fp,
        "items": [item.to_dict() for item in items],
    }
    avatar = normalize_avatar_file(avatar_file)
    if avatar:
        payload["avatar_file"] = avatar
    return payload


def choose_target(existing_names: List[str], last_payload: Optional[Dict[str, Any]], fingerprint: str) -> Tuple[str, bool]:
    names = sorted(existing_names)
    if names:
        last = names[-1]
        previous = last_payload if isinstance(last_payload, dict) else {}
        if previous.get("fingerprint") == fingerprint:
            return last, True
        try:
            sequence = int(last.split(".", 1)[0]) + 1
        except ValueError:
            sequence = len(names) + 1
    else:
        sequence = 1
    if sequence > 999:
        raise RunStaleError("当日快照已达 999 份上限：请清理旧快照或次日再试")
    return "%03d.json" % sequence, False


def snapshot_items(data: Dict[str, Any]) -> List[Item]:
    return [Item.from_dict(row) for row in data.get("items") or [] if isinstance(row, dict)]


def validate_snapshot(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("快照顶层必须是对象")
    for key in REQUIRED_KEYS:
        if key not in data:
            raise ValueError("快照缺少字段：%s" % key)
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("快照 schema 版本不支持")
    if not isinstance(data.get("items"), list):
        raise ValueError("快照缺少条目数组")
    for row in data["items"]:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("title"), str):
            raise ValueError("快照条目格式不合法")
    return data