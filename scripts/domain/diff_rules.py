"""NEW 判定与差异分析（纯函数）。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from domain.identity import normalize_url
from domain.errors import RunStaleError
from domain.models import Item
from domain.snapshot_rules import build_snapshot_payload, choose_target, fingerprint_of, normalize_avatar_file, normalize_cover_file

DIFF_SCHEMA_VERSION = 1
DRIFT_FIELDS = ("title", "summary", "url")


def new_flags(items: List[Item], seen_ids: Iterable[str], seen_urls: Iterable[str]) -> List[str]:
    ids = set(seen_ids)
    urls = set(seen_urls)
    flagged: List[str] = []
    for item in items:
        url_key = normalize_url(item.url) if item.url else ""
        item.is_new = item.id not in ids and (not url_key or url_key not in urls)
        if item.is_new:
            flagged.append(item.id)
    return flagged


def classify_changes(items: List[Item], baseline_items: List[Item]) -> List[Dict[str, Any]]:
    """与基线快照比对：按 id 或规范化 URL 对齐后，列出字段漂移。"""
    by_id = {entry.id: entry for entry in baseline_items}
    by_url = {normalize_url(entry.url): entry for entry in baseline_items if entry.url}
    changes: List[Dict[str, Any]] = []
    for item in items:
        base = by_id.get(item.id)
        if base is None and item.url:
            base = by_url.get(normalize_url(item.url))
        if base is None:
            continue
        fields = []
        for field in DRIFT_FIELDS:
            if str(getattr(item, field) or "") != str(getattr(base, field) or ""):
                fields.append(field)
        if fields:
            changes.append({"id": item.id, "fields": fields})
    return changes


def select_hot_reference(last_payload: Optional[Dict[str, Any]], yesterday_payload: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """diff/commit 共用：损坏的当日快照必须同样回退昨日，禁止两阶段分叉。"""
    if isinstance(last_payload, dict) and last_payload.get("items"):
        return last_payload
    return yesterday_payload if isinstance(yesterday_payload, dict) else None


def preserve_hot_first_seen(source: str, items: List[Item], previous: Optional[Dict[str, Any]]) -> List[Item]:
    """热榜没有真实发布时间；已见条目沿用首次见到的时间，避免指纹随时钟漂移。"""
    if source != "douyin_hot" or not isinstance(previous, dict):
        return items
    first_seen = {
        str(raw.get("id") or ""): str(raw.get("published_at") or "")
        for raw in (previous.get("items") or [])
        if isinstance(raw, dict) and raw.get("id") and raw.get("published_at")
    }
    for item in items:
        if item.id in first_seen:
            item.published_at = first_seen[item.id]
    return items


def plan_subject_diff(
    *,
    source: str,
    key: str,
    name: str,
    date_str: str,
    items: List[Item],
    new_ids: List[str],
    error: str = "",
    existing_names: Optional[List[str]] = None,
    last_payload: Optional[Dict[str, Any]] = None,
    avatar_file: str = "",
    changed: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """生成一个关注（或热榜）的差异条目；仅包含规划，不写任何文件。"""
    row: Dict[str, Any] = {
        "source": source,
        "key": key,
        "name": name,
        "date": date_str,
        "status": "ok",
        "error": str(error or ""),
        "items": len(items),
        "new_items": len(new_ids),
        "new_ids": list(new_ids),
        "changed": list(changed or []),
        "fingerprint": "",
        "snapshot": None,
        "overwrite": False,
        "avatar_file": normalize_avatar_file(avatar_file) if avatar_file else "",
    }
    if error and not items:
        row["status"] = "error"
        return row
    if not items:
        row["status"] = "empty"
        return row
    fingerprint = fingerprint_of(items)
    target_name, overwritten = choose_target(existing_names or [], last_payload, fingerprint)
    row["fingerprint"] = fingerprint
    row["overwrite"] = bool(overwritten)
    row["snapshot_name"] = target_name
    return row


def snapshot_rel_path(source: str, key: str, date_str: str, snapshot_name: str) -> str:
    from domain.identity import subject_dir_name

    if source == "douyin_hot":
        return "database/热榜/%s/%s" % (date_str, snapshot_name)
    if source == "bilibili":
        folder = "up主/%s" % subject_dir_name(source, key)
    elif source == "rss":
        folder = "rss/%s" % subject_dir_name(source, key)
    else:
        raise ValueError("未知来源：%s" % source)
    return "database/%s/%s/%s" % (folder, date_str, snapshot_name)


def build_snapshot_for_diff(row: Dict[str, Any], items: List[Item], fetched_at: str, previous: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    avatar = row.get("avatar_file") or ""
    if not avatar and row.get("overwrite") and isinstance(previous, dict):
        avatar = str(previous.get("avatar_file") or "")
    actual_fingerprint = fingerprint_of(items)
    planned_fingerprint = str(row.get("fingerprint") or "")
    if planned_fingerprint and planned_fingerprint != actual_fingerprint:
        raise RunStaleError("快照指纹与最终 items 不一致：请重新执行 diff")
    return build_snapshot_payload(row["source"], row["key"], row["name"], items, fetched_at, actual_fingerprint, avatar)


def apply_cover_mapping(items: List[Item], cover_map: Dict[str, str], subject: str = "") -> List[Item]:
    """把 grab 生成的 URL→文件名映射写到条目上（返回同一批对象）。

    仅保留给 v7 行为契约测试，生产路径不再调用。
    """
    prefix = subject + "|" if subject else ""
    for item in items:
        name = cover_map.get(prefix + item.id) or cover_map.get(item.id) or ""
        item.cover_file = normalize_cover_file(name)
    return items


def diff_totals(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    ok_rows = [row for row in rows if row.get("status") == "ok"]
    return {
        "subjects": len(rows),
        "snapshots": len(ok_rows),
        "overwritten": sum(1 for row in ok_rows if row.get("overwrite")),
        "new_snapshots": sum(1 for row in ok_rows if not row.get("overwrite")),
        "new_items": sum(int(row.get("new_items") or 0) for row in rows),
        "items": sum(int(row.get("items") or 0) for row in rows),
        "errors": sum(1 for row in rows if row.get("status") == "error"),
    }