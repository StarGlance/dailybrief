"""Filter, sort, section, and label normalized items into a ViewModel."""
from __future__ import annotations

from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Optional

from models import (
    SOURCE_LABELS,
    Item,
    ReportSpec,
    Section,
    ViewModel,
    cutoff_iso,
    now_iso,
    parse_iso,
    person_identity,
)
__all__ = ["compose_view_model"]


def _in_people(item: Item, names: List[str]) -> bool:
    """Display-name match, for legacy rows and --person only.

    A name must prefix nothing arbitrary: either the whole author, or its
    suffix (「何同学」 still finds 「老师好我叫何同学」), never a substring that
    would also hit 「何同学Plus」.
    """
    author = (item.author or "").strip()
    if not names or not author:
        return False
    for name in names:
        name = (name or "").strip()
        if len(name) >= 2 and (name == author or author.endswith(name)):
            return True
    return False


def _people_matchers(config: Dict[str, Any]) -> List[Dict[str, str]]:
    """(name, source, identity) per follow, for owner-first matching."""
    matchers: List[Dict[str, str]] = []
    for person in config.get("people") or []:
        name = str(person.get("输入") or "").strip()
        source = str(person.get("平台") or "").strip()
        key = person_identity(source, str(person.get("id") or ""), str(person.get("url") or name))
        matchers.append({"name": name, "source": source, "key": key})
    return matchers


def _in_configured(item: Item, matchers: List[Dict[str, str]]) -> bool:
    """Owner identity first; names only for rows written before owner_id."""
    keys = {(matcher["source"], matcher["key"]) for matcher in matchers if matcher.get("key")}
    if item.owner_id and (item.source, item.owner_id) in keys:
        return True
    if item.owner_id and keys:
        return False
    return _in_people(item, [matcher["name"] for matcher in matchers if matcher.get("name")])


def _matches(item: Item, spec: ReportSpec) -> bool:
    if spec.people and not _in_people(item, spec.people):
        return False
    if spec.zones and item.zone not in spec.zones:
        return False
    if spec.query:
        needle = spec.query.lower()
        haystack = " ".join([item.title, item.summary, item.author, item.zone]).lower()
        if needle not in haystack:
            return False
    return True


def _limit(items: List[Item], count: int) -> List[Item]:
    if count and count > 0:
        return items[: min(count, 100)]
    return items


def _by_author(items: List[Item], per_person: int) -> List[Item]:
    counts: Dict[str, int] = {}
    result: List[Item] = []
    for item in items:
        key = item.author or item.source
        if counts.get(key, 0) >= per_person:
            continue
        counts[key] = counts.get(key, 0) + 1
        result.append(item)
    return result


def _sections_for_daily(items: List[Item], config: Dict[str, Any]) -> List[Section]:
    matchers = _people_matchers(config)
    per_person = int((config.get("content") or {}).get("per_person", 2))
    hot_limit = int((config.get("content") or {}).get("hot_limit", 10))
    today = parse_iso(now_iso()).astimezone().strftime("%Y-%m-%d")
    hot = [
        item
        for item in items
        if item.source == "douyin_hot"
        and parse_iso(item.published_at).astimezone().strftime("%Y-%m-%d") == today
    ]
    following = [item for item in items if _in_configured(item, matchers)]
    following_display = _limit(_by_author(following, per_person), 8)
    used = {item.id for item in hot} | {item.id for item in following_display}
    digest_pool = [item for item in items if item.id not in used]
    digest_items = _limit(digest_pool, 5)
    used |= {item.id for item in digest_items}
    others = [item for item in items if item.id not in used]
    sections: List[Section] = []
    if following_display:
        sections.append(Section("following", "关注提醒", following_display, "你关注的人有新内容。"))
    if digest_items:
        sections.append(Section("digest", "今日速览", digest_items, "先看这几条，下面的分区可以慢慢翻。"))
    if hot:
        sections.append(Section("hot", "抖音热榜", _limit(hot, hot_limit), "热榜只代表在榜，不代表结论。"))
    zones: "OrderedDict[str, List[Item]]" = OrderedDict()
    for item in others:
        zones.setdefault(item.zone or "关注", []).append(item)
    for zone, zone_items in zones.items():
        sections.append(Section("zone-%s" % zone, zone, _limit(zone_items, 6)))
    return sections


def _sections_for_search(items: List[Item], spec: ReportSpec) -> List[Section]:
    title = "筛选结果"
    if spec.people:
        title = "筛选内容 · %s" % " / ".join(spec.people)
    elif spec.zones:
        title = "筛选内容 · %s" % " / ".join(spec.zones)
    elif spec.query:
        title = "筛选内容 · %s" % spec.query[:80]
    return [Section("search", title, _limit(items, spec.limit or 30), "只显示匹配当前条件的条目。")]


def _sections_for_archive(items: List[Item], spec: ReportSpec) -> List[Section]:
    grouped: "OrderedDict[str, List[Item]]" = OrderedDict()
    for item in items:
        day = parse_iso(item.published_at).astimezone().strftime("%Y-%m-%d")
        grouped.setdefault(day, []).append(item)
    sections = []
    for day, day_items in grouped.items():
        sections.append(Section("day-%s" % day, day, _limit(day_items, spec.limit or 30)))
    return sections


def _labels(sources: Iterable[str]) -> str:
    return "、".join(SOURCE_LABELS.get(str(source), str(source)) for source in sources)


ONLINE_MODES = ("live", "revalidated")
CACHE_MODES = ("cache", "stale-cache", "offline")


def _is_online(mode: str, counts: Dict[str, int]) -> bool:
    """A mixed source counts as online only if some of its fetches were online."""
    if mode == "mixed":
        return (
            int((counts or {}).get("live", 0)) + int((counts or {}).get("revalidated", 0))
        ) > 0
    return mode in ONLINE_MODES


def _build_statuses(
    errors: List[str],
    degraded: List[str],
    source_modes: Dict[str, str],
    mode_counts: Dict[str, Dict[str, int]],
    new_count: int,
    spec: ReportSpec,
    skipped: int,
    empty: bool,
) -> List[Dict[str, str]]:
    statuses: List[Dict[str, str]] = []
    modes = {source: mode for source, mode in (source_modes or {}).items() if mode != "not-configured"}
    cached = [source for source, mode in modes.items() if mode in CACHE_MODES]
    mixed = [source for source, mode in modes.items() if mode == "mixed"]
    bridged = [source for source, mode in modes.items() if mode == "inbox"]
    # "mixed" alone proves nothing: only per-mode counts say whether this run
    # reached the network at all.
    online = [
        source
        for source, mode in modes.items()
        if _is_online(mode, (mode_counts or {}).get(source) or {})
    ]
    if errors:
        statuses.append({"level": "warn", "text": "部分来源不可用：%s。" % "；".join(errors[:3])})
    if modes and not online:
        statuses.append({"level": "error", "text": "本次未联网成功，以下为缓存或宿主桥内容。"})
    if mixed:
        parts = []
        for source in mixed:
            counts = (mode_counts or {}).get(source) or {}
            online = int(counts.get("live", 0)) + int(counts.get("revalidated", 0))
            offline = (
                int(counts.get("cache", 0))
                + int(counts.get("stale-cache", 0))
                + int(counts.get("offline", 0))
            )
            parts.append("%s（在线 %d / 缓存 %d）" % (SOURCE_LABELS.get(source, source), online, offline))
        statuses.append({"level": "warn", "text": "以下来源部分订阅使用缓存：%s。" % "；".join(parts)})
    elif cached:
        statuses.append({"level": "warn", "text": "以下来源使用缓存，可能不是最新：%s。" % _labels(cached)})
    elif degraded and not modes:
        statuses.append({"level": "warn", "text": "以下来源用了缓存：%s。" % "、".join(degraded[:3])})
    if bridged:
        statuses.append({"level": "info", "text": "以下来源来自宿主桥，未直接验证：%s。" % _labels(bridged)})
    if skipped and skipped > 0:
        statuses.append({"level": "warn", "text": "本轮预算内未抓完 %d 人，本次未覆盖。" % skipped})
    if spec.kind == "daily" and new_count == 0 and not empty:
        statuses.append({"level": "info", "text": "今天没有新内容，以下是最近 %d 天的回顾。" % spec.days})
    return statuses[:12]


def compose_view_model(
    items: List[Item],
    config: Dict[str, Any],
    spec: ReportSpec,
    errors: Optional[List[str]] = None,
    degraded: Optional[List[str]] = None,
    source_modes: Optional[Dict[str, str]] = None,
    new_ids: Optional[set] = None,
    skipped: int = 0,
    mode_counts: Optional[Dict[str, Dict[str, int]]] = None,
) -> ViewModel:
    errors = list(errors or [])
    degraded = list(degraded or [])
    new_set = set(new_ids or set())
    cutoff = cutoff_iso(spec.days)
    filtered: List[Item] = []
    seen = set()
    for item in items:
        if item.id in seen:
            continue
        if item.published_at < cutoff:
            continue
        if not _matches(item, spec):
            continue
        seen.add(item.id)
        item.is_new = item.id in new_set
        filtered.append(item)
    filtered.sort(key=lambda item: (0 if item.is_new else 1, -parse_iso(item.published_at).timestamp()))

    if spec.kind == "search":
        sections = _sections_for_search(filtered, spec)
    elif spec.kind == "archive":
        sections = _sections_for_archive(filtered, spec)
    else:
        sections = _sections_for_daily(filtered, config)

    empty = not filtered
    if empty:
        sections = [Section("empty", "暂无内容", [], "这次没有抓到符合条件的内容；可以换个人、放宽天数，或先看热榜。")]

    new_total = sum(1 for item in filtered if item.is_new)
    rendered_new = sum(1 for section in sections for item in section.items if item.is_new)
    statuses = _build_statuses(
        errors,
        degraded,
        source_modes or {},
        mode_counts or {},
        new_total,
        spec,
        skipped,
        empty,
    )
    notice = " ".join(status["text"] for status in statuses)[:900]

    today = parse_iso(now_iso()).astimezone().strftime("%Y-%m-%d")
    subtitle = "今日速览" if spec.kind == "daily" else ("筛选内容" if spec.kind == "search" else "回看")
    content = config.get("content") or {}
    custom_title = str(content.get("title") or "信息总结").strip() or "信息总结"
    custom_footer = str(content.get("footer") or "").strip()
    footer = custom_footer or "信息总结 · 入口显示最近 %d 天 · 生成于 %s" % (spec.days, now_iso())
    return ViewModel(
        title=custom_title,
        subtitle="%s · %s" % (today, subtitle),
        date=today,
        sections=sections,
        notice=notice,
        footer=footer,
        meta={
            "kind": spec.kind,
            "layout": spec.layout,
            "items": sum(len(section.items) for section in sections),
            "new": rendered_new,
            "new_total": new_total,
            "skipped": int(skipped or 0),
            "sources": sorted(set(item.source for item in filtered)),
            "errors": errors,
            "degraded": degraded,
            "source_modes": source_modes or {},
            "mode_counts": mode_counts or {},
        },
        statuses=statuses,
    )
