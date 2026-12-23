"""页面内联数据：详情载荷、页面数据与脚本安全转义。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from domain.models import source_label
from shared import constants as limits
from shared.time import time_label


def json_for_script(data: Any) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        text.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def zone_names_of(view: Dict[str, Any], identity: str) -> List[str]:
    return list((view.get("zones_of") or {}).get(identity, []))


def detail_ids(view: Dict[str, Any]) -> Dict[str, str]:
    ids: Dict[str, str] = {}
    for index, block in enumerate(view.get("blocks") or []):
        identity = str(block.get("identity") or "")
        if identity and identity not in ids:
            ids[identity] = "detail-%d" % index
    return ids


def build_detail_payload(view: Dict[str, Any], covers: Dict[str, str], avatars: Dict[str, str], detail_ids_map: Dict[str, str]) -> Dict[str, Any]:
    """按身份生成唯一详情载荷：同一 UP 出现在多个分区时共用同一份数据。"""
    from presentation.composer import iter_ordered_blocks

    payload: Dict[str, Any] = {}
    limit = max(0, int(limits.DETAIL_ITEMS_MAX))
    for block in iter_ordered_blocks(view):
        identity = str(block.get("identity") or "")
        detail_id = detail_ids_map.get(identity)
        if not identity or not detail_id or detail_id in payload:
            continue
        all_items = list(block.get("all_items") or block.get("items") or [])
        total = int(block.get("total", len(all_items)) or 0)
        shown = all_items[:limit]
        payload[detail_id] = {
            "n": str(block.get("name") or identity),
            "s": block.get("source_label") or "",
            "t": total,
            "a": avatars.get(identity, ""),
            "z": zone_names_of(view, identity),
            "i": [
                {
                    "i": item.id,
                    "t": item.title,
                    "s": item.summary,
                    "u": item.url,
                    "r": source_label(item.source),
                    "a": item.author,
                    "p": time_label(item.published_at) if item.published_at else "",
                    "n": 1 if item.is_new else 0,
                    "c": covers.get(item.id, "") if not item.hide_cover else "",
                }
                for item in shown
            ],
        }
    return payload


def page_data(view: Dict[str, Any], details: Dict[str, Any], assets: Dict[str, str]) -> Dict[str, Any]:
    return {
        "date": view["date"],
        "data_date": view["data_date"],
        "totals": view["totals"],
        "status": [entry.get("text", "") for entry in view["status"]],
        "details": details,
        "assets": assets,
    }