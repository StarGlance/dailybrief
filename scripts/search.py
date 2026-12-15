import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

import config as config_mod
import database
import limits
import paths
import render
from media import inline_named
from models import Item, date_minus_days, safe_timestamp, time_label

SEARCH_FILE_NAME = "全库搜索.html"
SEARCH_TEMPLATE_FILES = ("search.html", "search.js", "style.css", "ui.js")


class SearchError(RuntimeError):
    pass


def _zones_map(config: Dict[str, Any]) -> Dict[str, List[str]]:
    mapping: Dict[str, List[str]] = {}
    for zone in config.get("zones") or []:
        for member in zone.get("members") or []:
            mapping.setdefault(str(member), []).append(str(zone.get("name") or ""))
    return mapping


def _entry_payload(item: Item, date_str: str, page_name: str, zones: Dict[str, List[str]]) -> Dict[str, Any]:
    owner = item.owner_id
    if item.source == "bilibili" and owner:
        owner = "bilibili:%s" % owner
    return {
        "t": item.title,
        "s": item.summary,
        "a": item.author,
        "src": item.source,
        "src_label": render.SOURCE_LABELS.get(item.source, item.source),
        "z": zones.get(owner, []) if owner else [],
        "p": time_label(item.published_at),
        "ps": safe_timestamp(item.published_at),
        "u": item.url,
        "pg": urllib.parse.quote(page_name) if page_name else "",
        "c": Path(item.cover_file).name if item.cover_file else "",
        "d": date_str,
    }


def build_index(
    config: Dict[str, Any],
    base: Optional[Path] = None,
    days: int = limits.INDEX_MAX_DAYS,
    index: Optional[Dict[Any, Any]] = None,
    cache: Optional[Dict[Any, Any]] = None,
) -> Dict[str, Any]:
    days = max(1, int(days))
    keep_from = date_minus_days(days - 1)
    enabled = {config_mod.person_identity_of(person) for person in config_mod.enabled_people(config)}
    pages = render.newest_by_date(base)
    zones = _zones_map(config)
    if index is None:
        index = database.snapshot_index(base)
    rows = sorted((row for rows in index.values() for row in rows), key=lambda row: (row["date"], row["sequence"]))
    winners: Dict[str, tuple] = {}
    snapshots = []
    for row in reversed(rows):
        if row["date"] < keep_from:
            continue
        if row["source"] != "douyin_hot" and row["key"] not in enabled:
            continue
        try:
            data = database.load_snapshot(row["path"], cache)
        except database.DatabaseError:
            continue
        raw_items = data.get("items") or []
        page_name = pages.get(row["date"], "")
        snapshots.append((raw_items, row["date"]))
        for raw in reversed(raw_items):
            if not isinstance(raw, dict):
                continue
            item_id = str(raw.get("id") or "")
            if item_id and item_id not in winners:
                winners[item_id] = (raw, row["date"], page_name)
    ordered_ids: List[str] = []
    emitted = set()
    for raw_items, _date in reversed(snapshots):
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            item_id = str(raw.get("id") or "")
            if item_id in winners and item_id not in emitted:
                emitted.add(item_id)
                ordered_ids.append(item_id)
    latest: Dict[str, Dict[str, Any]] = {}
    for item_id in ordered_ids:
        raw, date_str, page_name = winners[item_id]
        item = Item.from_dict(raw)
        if item.id:
            latest[item.id] = _entry_payload(item, date_str, page_name, zones)

    entries = sorted(
        latest.values(), key=lambda row: (1 if row["ps"] != 0 else 0, row["ps"]), reverse=True
    )
    total = len(entries)
    kept = entries[: limits.INDEX_MAX_ITEMS]
    truncated = total > len(kept)
    dates = sorted({row["d"] for row in entries})
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "days": days,
        "total": total,
        "kept": len(kept),
        "truncated": truncated,
        "from": dates[0] if dates else "",
        "to": dates[-1] if dates else "",
        "items": kept,
    }


def _data_json(index: Dict[str, Any], assets: Dict[str, str]) -> str:
    payload = {key: value for key, value in index.items() if key != "generated_at"}
    payload["assets"] = assets
    return render.json_for_script(payload)


def _search_html(index: Dict[str, Any], template_dir: Path, base: Optional[Path], assets: Dict[str, str]) -> str:
    meta = "近 %d 天 · %d 条" % (index["days"], index["total"])
    if index["truncated"]:
        meta += "（索引上限 %d 条，已截断）" % limits.INDEX_MAX_ITEMS
    footer = "每日社媒简报 %s · 单文件离线搜索 · 索引来自 database/" % paths.version(base)
    newest = render.newest_by_date(base)
    newest_name = newest.get(index["to"] or "") or (sorted(newest.values())[-1] if newest else "")
    backlink = (
        '<a class="backlink" href="%s">← 打开 %s</a>' % (urllib.parse.quote(newest_name), render.esc(newest_name))
        if newest_name
        else ""
    )
    template_text = (template_dir / "search.html").read_text(encoding="utf-8")
    return render.fill_template(
        template_text,
        {
            "{{RANGE_LABEL}}": render.esc("%s 至 %s" % (index["from"], index["to"]) if index["from"] else "暂无数据"),
            "{{META}}": render.esc(meta),
            "{{FOOTER}}": render.esc(footer),
            "{{BACKLINK}}": backlink,
            "{{STYLE}}": (template_dir / "style.css").read_text(encoding="utf-8").strip(),
            "{{DATA}}": _data_json(index, assets),
            "{{UI_JS}}": (template_dir / "ui.js").read_text(encoding="utf-8").strip(),
            "{{SEARCH_JS}}": (template_dir / "search.js").read_text(encoding="utf-8").strip(),
        },
        error_cls=SearchError,
        label="搜索模板占位符未替换",
    )

def write_search_page(index: Dict[str, Any], base: Optional[Path] = None) -> Dict[str, Any]:
    template_dir = paths.template_dir(base)
    for name in SEARCH_TEMPLATE_FILES:
        if not (template_dir / name).is_file():
            raise SearchError("模板缺失：assets/template/%s" % name)
    cover_names: List[str] = []
    for row in index["items"]:
        name = str(row.get("c") or "")
        if name and name not in cover_names:
            cover_names.append(name)
    assets = inline_named(cover_names, base)
    html_text = _search_html(index, template_dir, base, assets)
    payload = render.BOM + html_text.encode("utf-8")
    if len(payload) > limits.PAGE_HTML_MAX_BYTES:
        raise SearchError("搜索页超过体积上限")
    folder = paths.result_dir(base)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / SEARCH_FILE_NAME
    changed = True
    if target.is_file():
        try:
            changed = target.read_bytes() != payload
        except OSError:
            changed = True
    if changed:
        paths.atomic_write_bytes(target, payload)
    return {
        "ok": True,
        "file": str(target),
        "name": SEARCH_FILE_NAME,
        "bytes": len(payload),
        "total": index["total"],
        "kept": index["kept"],
        "truncated": index["truncated"],
        "covers": len(assets),
        "changed": changed,
    }


def refresh(
    base: Optional[Path] = None,
    days: int = limits.INDEX_MAX_DAYS,
    index: Optional[Dict[Any, Any]] = None,
    cache: Optional[Dict[Any, Any]] = None,
) -> Dict[str, Any]:
    config = config_mod.load_config(base)
    index = build_index(config, base, days=days, index=index, cache=cache)
    result = write_search_page(index, base)
    result["from"] = index["from"]
    result["to"] = index["to"]
    return result
