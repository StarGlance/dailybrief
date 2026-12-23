"""视图组装：把配置与快照整理成页面块（只读；不联网、不写文件）。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from domain import config_rules as config_mod
from domain import diff_rules, snapshot_rules
from domain.models import Item
from shared import constants as limits
from shared.time import safe_timestamp, shift_date, time_label


def _sort_items(items: List[Item]) -> List[Item]:
    def sort_key(item: Item) -> Tuple[int, int]:
        stamp = safe_timestamp(item.published_at)
        return (1 if stamp != 0 else 0, stamp)

    return sorted(items, key=sort_key, reverse=True)


def _is_stale(items: List[Item], baseline_items: Optional[List[Item]]) -> bool:
    if baseline_items is None:
        return False
    baseline_ids = {entry.id for entry in baseline_items}
    return bool(baseline_ids) and baseline_ids == {entry.id for entry in items}


def _freshness_text(freshness_state: str, meta: Dict[str, Any], fetched_at: str) -> str:
    if freshness_state == "unchanged":
        return "没有更新"
    if freshness_state == "not_fetched":
        day = str(meta.get("date") or "")
        if len(day) >= 10:
            day = day[5:]
        return "数据截至 %s · 今日未抓取" % day
    if fetched_at:
        return "最新更新 %s" % time_label(fetched_at, "%m-%d")
    return ""


def _make_block(
    person: Dict[str, Any],
    identity: str,
    source: str,
    meta: Dict[str, Any],
    fetched_at: str,
    items: List[Item],
    selected: List[Item],
    stale: bool,
    hide_cover: bool,
    freshness_state: str,
    avatar_file: str = "",
) -> Dict[str, Any]:
    freshness = _freshness_text(freshness_state, meta, fetched_at)
    return {
        "kind": "person",
        "identity": identity,
        "name": str(person.get("name") or identity),
        "platform": source,
        "source_label": config_mod.PLATFORM_LABELS.get(source, source),
        "items": selected,
        "all_items": list(items),
        "avatar_file": snapshot_rules.normalize_avatar_file(avatar_file),
        "total": len(items),
        "fetched_at": fetched_at,
        "fetched_date": meta["date"],
        "freshness": freshness,
        "freshness_state": freshness_state,
        "stale": stale,
        "hide_cover": hide_cover,
        "new_count": sum(1 for item in selected if item.is_new),
    }


def _subject_block(
    person: Dict[str, Any],
    identity: str,
    page_date: str,
    per_person: int,
    hide_stale: bool,
    repo: Any,
    cache: Optional[Dict[Any, Any]] = None,
    index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]] = None,
) -> Optional[Dict[str, Any]]:
    source = str(person.get("platform") or "")
    found = repo.latest_snapshot(source, identity, page_date, cache=cache, index=index)
    if found is None:
        return None
    meta, data = found
    fetched_at = str(data.get("fetched_at") or "")
    items = _sort_items(snapshot_rules.snapshot_items(data))
    seen_ids, seen_urls = repo.history_keys(source, identity, fetched_at, exclude=meta["path"], cache=cache, index=index)
    diff_rules.new_flags(items, seen_ids, seen_urls)
    selected = items[: max(1, per_person)]
    fetched_date = str(meta.get("date") or "")
    if fetched_date < page_date:
        freshness_state = "not_fetched"
        stale = False
    else:
        baseline = repo.latest_snapshot(source, identity, shift_date(page_date, -1), cache=cache, index=index)
        stale = _is_stale(items, snapshot_rules.snapshot_items(baseline[1]) if baseline else None)
        freshness_state = "unchanged" if stale else "fresh"
    hide_cover = bool(hide_stale and stale)
    if hide_cover:
        for item in items:
            item.hide_cover = True
    return _make_block(
        person,
        identity,
        source,
        meta,
        fetched_at,
        items,
        selected,
        stale,
        hide_cover,
        freshness_state,
        avatar_file=snapshot_rules.avatar_file_of(data),
    )


def _build_person_blocks(
    people: List[Dict[str, Any]],
    page_date: str,
    per_person: int,
    hide_stale: bool,
    repo: Any,
    cache: Optional[Dict[Any, Any]] = None,
    index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]] = None,
) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    blocks: Dict[str, Dict[str, Any]] = {}
    used_dates: List[str] = []
    for person in people:
        identity = config_mod.person_identity_of(person)
        block = _subject_block(person, identity, page_date, per_person, hide_stale, repo, cache=cache, index=index)
        if block is None:
            continue
        blocks[identity] = block
        if block["fetched_date"]:
            used_dates.append(block["fetched_date"])
    return (blocks, used_dates)


def _build_hot(hot_limit: int, page_date: str, repo: Any, cache: Optional[Dict[Any, Any]] = None, index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    found = repo.latest_snapshot("douyin_hot", "hot", page_date, cache=cache, index=index)
    if found is None:
        return (None, "")
    hot_items = _sort_items(snapshot_rules.snapshot_items(found[1]))[:hot_limit]
    if not hot_items:
        return (None, "")
    hot_date = found[0]["date"]
    hot = {"kind": "hot", "items": hot_items, "total": len(hot_items), "date": hot_date, "stale": hot_date != page_date}
    return (hot, hot_date)


def _group_sections(config: Dict[str, Any], blocks: Dict[str, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, List[str]]]:
    zones_of: Dict[str, List[str]] = {identity: [] for identity in blocks}
    assigned = set()
    zones: List[Dict[str, Any]] = []
    for zone in config.get("zones") or []:
        zone_name = str(zone.get("name") or "")
        zone_blocks = []
        for member in zone.get("members") or []:
            block = blocks.get(member)
            if block is None:
                continue
            zone_blocks.append(block)
            assigned.add(member)
            zones_of[member].append(zone_name)
        if zone_blocks:
            zones.append({"name": zone_name, "blocks": zone_blocks})
    unclassified = [block for identity, block in blocks.items() if identity not in assigned]
    return (unclassified, zones, zones_of)


def _build_status(data_date: str, hot: Optional[Dict[str, Any]], not_fetched_people: List[str], has_content: bool) -> List[Dict[str, str]]:
    status: List[Dict[str, str]] = []
    if data_date:
        status.append({"level": "info", "text": "数据截至 %s" % data_date})
    else:
        status.append({"level": "warn", "text": "数据库为空，先运行 web-read 抓取"})
    if hot and hot.get("stale"):
        status.append({"level": "warn", "text": "热榜今日未取到，以下为 %s 的榜单" % hot["date"]})
    if not_fetched_people:
        shown = "、".join(not_fetched_people[:3])
        more = " 等 %d 人" % len(not_fetched_people) if len(not_fetched_people) > 3 else ""
        status.append({"level": "warn", "text": "部分关注今日未抓取：%s%s" % (shown, more)})
    if not has_content:
        status.append({"level": "warn", "text": "今天没有可用内容"})
    return status


def _collect_totals(blocks: List[Dict[str, Any]], hot: Optional[Dict[str, Any]], zones: List[Dict[str, Any]]) -> Dict[str, int]:
    total_items = sum(len(block["items"]) for block in blocks)
    if hot:
        total_items += len(hot["items"])
    return {"items": total_items, "new": sum(block["new_count"] for block in blocks), "subjects": len(blocks), "zones": len(zones)}


def _collect_sources(blocks: List[Dict[str, Any]], hot: Optional[Dict[str, Any]]) -> List[str]:
    sources: List[str] = []
    for block in blocks:
        if block["platform"] not in sources:
            sources.append(block["platform"])
    if hot and "douyin_hot" not in sources:
        sources.insert(0, "douyin_hot")
    return sources


def build_view(config: Dict[str, Any], page_date: str, repo: Any, cache: Optional[Dict[Any, Any]] = None) -> Dict[str, Any]:
    settings = config.get("settings") or {}
    per_person = int(settings.get(config_mod.SETTING_PER_PERSON, limits.PER_PERSON_DEFAULT))
    hot_limit = int(settings.get(config_mod.SETTING_HOT, limits.HOT_LIMIT_DEFAULT))
    hide_stale = bool(settings.get(config_mod.SETTING_HIDE_STALE, False))
    index = repo.snapshot_index()
    blocks, used_dates = _build_person_blocks(config_mod.enabled_people(config), page_date, per_person, hide_stale, repo, cache=cache, index=index)
    hot, hot_date = _build_hot(hot_limit, page_date, repo, cache=cache, index=index)
    if hot_date:
        used_dates.append(hot_date)
    unclassified, zones, zones_of = _group_sections(config, blocks)
    all_blocks = list(blocks.values())
    data_date = max(used_dates) if used_dates else ""
    not_fetched_people = [block["name"] for block in all_blocks if block["fetched_date"] and block["fetched_date"] < page_date]
    has_content = bool(all_blocks) or bool(hot)
    return {
        "date": page_date,
        "data_date": data_date,
        "hot": hot,
        "unclassified": unclassified,
        "zones": zones,
        "blocks": all_blocks,
        "zones_of": zones_of,
        "status": _build_status(data_date, hot, not_fetched_people, has_content),
        "totals": _collect_totals(all_blocks, hot, zones),
        "sources": _collect_sources(all_blocks, hot),
        "empty": not all_blocks and (not hot),
        "fetched_latest": max((block["fetched_at"] for block in all_blocks), default=""),
    }


def iter_ordered_blocks(view: Dict[str, Any]):
    for block in view.get("blocks") or []:
        yield block


def view_items(view: Dict[str, Any], include_detail: bool = False) -> List[Item]:
    collected: List[Item] = []
    seen = set()

    def add(item: Item) -> None:
        if item.id not in seen:
            seen.add(item.id)
            collected.append(item)

    if view.get("hot"):
        for item in view["hot"]["items"]:
            add(item)
    for block in view.get("unclassified") or []:
        for item in block["items"]:
            add(item)
    for zone in view.get("zones") or []:
        for block in zone["blocks"]:
            for item in block["items"]:
                add(item)
    if include_detail:
        limit = max(0, int(limits.DETAIL_ITEMS_MAX))
        for block in iter_ordered_blocks(view):
            for item in (block.get("all_items") or [])[:limit]:
                add(item)
    return collected
