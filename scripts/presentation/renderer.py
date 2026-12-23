"""单文件渲染：样式、脚本、数据、图片全部内联的 HTML（纯模板替换，不读写业务数据）。

产物形如 result/2026-12-15-第1期.html 与 result/全库搜索.html。
"""
from __future__ import annotations

import html
import re
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from domain.errors import RenderError, SearchError
from domain.models import Item, SOURCE_LABELS, source_label
from presentation import page_data
from presentation.inline_media import inline_named
from shared import constants as limits
from shared import paths
from shared.time import safe_timestamp, time_label

WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
HOT_TITLE = SOURCE_LABELS["douyin_hot"]
FOLLOW_TITLE = "关注提醒"
TEMPLATE_FILES = ("page.html", "style.css", "ui.js", "app.js")
SEARCH_TEMPLATE_FILES = ("search.html", "search.js", "style.css", "ui.js")
SEARCH_FILE_NAME = "全库搜索.html"
BOM = b"\xef\xbb\xbf"


def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def date_label(date_str: str) -> str:
    try:
        parsed = datetime.strptime(date_str, "%Y-%m-%d").date()
        return "%s %s" % (date_str, WEEKDAYS[parsed.weekday()])
    except ValueError:
        return date_str


def _search_blob(*parts: Any) -> str:
    return esc(" ".join(str(part) for part in parts if part).lower())


def _link_html(url: str, title: str) -> str:
    if not url:
        return title
    return '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (esc(url), title)


def _render_status(status: List[Dict[str, str]]) -> str:
    chips = []
    for entry in status or []:
        text = str(entry.get("text") or "").strip()
        if not text:
            continue
        level = " is-warn" if entry.get("level") == "warn" else ""
        chips.append('<span class="status-chip%s">%s</span>' % (level, esc(text)))
    return "".join(chips)


def _render_toc(view: Dict[str, Any]) -> str:
    links = []
    if view.get("hot"):
        links.append('<a href="#sec-hot">热榜</a>')
    if view.get("unclassified"):
        links.append('<a href="#sec-follow">关注</a>')
    for index, zone in enumerate(view.get("zones") or []):
        links.append('<a href="#sec-zone-%d">%s</a>' % (index + 1, esc(zone["name"])))
    if len(links) < 2:
        return ""
    return '<nav class="toc" aria-label="分区导航">%s</nav>' % "".join(links)


def _img_html(name: str, assets: Dict[str, str], inlined: List[str], attrs: str = ' alt="" decoding="async"') -> str:
    """同一张图在 HTML 里只内联一次；再次出现只写 data-asset，由前端按名字复用。"""
    if name not in inlined:
        inlined.append(name)
        return '<img src="%s" data-asset="%s"%s>' % (esc(assets[name]), esc(name), attrs)
    return '<img data-asset="%s"%s>' % (esc(name), attrs)


def _render_card(
    item: Item,
    covers: Dict[str, str],
    assets: Dict[str, str],
    zone_names: List[str],
    owner_name: str,
    placeholder: bool = False,
    inlined: Optional[List[str]] = None,
) -> str:
    title_html = _link_html(item.url, esc(item.title))
    meta = []
    if item.is_new:
        meta.append('<span class="badge-new">NEW</span>')
    meta.append('<span class="src">%s</span>' % esc(source_label(item.source)))
    if item.author:
        meta.append("<span>%s</span>" % esc(item.author))
    if item.published_at:
        meta.append("<time>%s</time>" % esc(time_label(item.published_at)))
    name = covers.get(item.id, "") if not item.hide_cover else ""
    thumb = ""
    if name and name in assets:
        seen = inlined is not None and name in inlined
        thumb = '<div class="thumb%s">%s</div>' % (
            " is-empty" if seen else "",
            _img_html(name, assets, inlined if inlined is not None else []),
        )
    elif placeholder:
        thumb = '<div class="thumb is-empty" aria-hidden="true"></div>'
    blob = _search_blob(item.title, item.summary, item.author, owner_name, source_label(item.source), " ".join(zone_names))
    attrs = ' data-id="%s" data-search="%s"' % (esc(item.id), blob)
    return '<article class="card"%s>%s<div class="body"><h4>%s</h4><p>%s</p><div class="meta">%s</div></div></article>' % (
        attrs,
        thumb,
        title_html,
        esc(item.summary),
        "".join(meta),
    )


def _render_hot(view: Dict[str, Any]) -> str:
    hot = view.get("hot")
    if not hot:
        return ""
    cards = []
    for index, item in enumerate(hot["items"]):
        title = _link_html(item.url, esc(item.title))
        blob = _search_blob(item.title, item.author, HOT_TITLE)
        cards.append('<article class="hotitem%s" data-id="%s" data-search="%s"><span class="rank">%d</span><h3>%s</h3></article>' % (" top" if index < 3 else "", esc(item.id), blob, index + 1, title))
    hot_date = str(hot.get("date") or "")
    day = hot_date[5:] if len(hot_date) >= 10 else hot_date
    stale_class = " is-stale" if hot.get("stale") else ""
    return '<section class="sec%s" id="sec-hot" data-sec="%s"><div class="sechead"><h2>%s<span class="hdate">%s</span></h2><span class="count">%d 条</span></div><div class="hotlist">%s</div></section>' % (
        stale_class,
        esc(HOT_TITLE),
        esc(HOT_TITLE),
        esc(day),
        len(cards),
        "".join(cards),
    )


def _avatar_initial(name: Any) -> str:
    compact = "".join(str(name or "").split())
    if not compact:
        return "?"
    first = compact[0]
    if "a" <= first <= "z":
        first = first.upper()
    return first


def _avatar_visual(name: Any, asset_name: str, assets: Dict[str, str], inlined: Optional[List[str]] = None) -> str:
    if asset_name and asset_name in assets:
        return _img_html(asset_name, assets, inlined if inlined is not None else [], ' class="avatar-img" alt="" decoding="async"')
    return '<span class="avatar-fallback" aria-hidden="true">%s</span>' % esc(_avatar_initial(name))


def _avatar_button(name: Any, asset_name: str, assets: Dict[str, str], total: int, detail_id: str, inlined: Optional[List[str]] = None) -> str:
    label = "查看 %s 的全部 %d 条" % (str(name or ""), int(total))
    return '<button type="button" class="avatar avatar-btn" data-detail-target="%s" aria-label="%s" title="查看全部条目">%s</button>' % (
        esc(detail_id),
        esc(label),
        _avatar_visual(name, asset_name, assets, inlined),
    )


def _pmeta_html(block: Dict[str, Any], detail_id: str) -> str:
    total = int(block.get("total", len(block.get("items") or [])) or 0)
    parts = []
    freshness = str(block.get("freshness") or "")
    if freshness:
        stale_class = " stale" if block.get("stale") else ""
        parts.append('<span class="pmeta%s">%s</span>' % (stale_class, esc(freshness)))
    if total > 0 and detail_id:
        parts.append('<button type="button" class="pall" data-detail-target="%s">全部 %d 条</button>' % (esc(detail_id), total))
    elif total > 0:
        parts.append('<span class="pall">全部 %d 条</span>' % total)
    if not parts:
        parts.append('<span class="pmeta">暂无条目</span>')
    return "".join(parts)


def _render_block(
    block: Dict[str, Any],
    covers: Dict[str, str],
    assets: Dict[str, str],
    zone_names: List[str],
    detail_id: str,
    avatars: Dict[str, str],
    inlined: Optional[List[str]] = None,
) -> str:
    identity = str(block.get("identity") or "")
    name = str(block.get("name") or identity)
    total = int(block.get("total", len(block.get("items") or [])) or 0)
    avatar = _avatar_button(name, avatars.get(identity, ""), assets, total, detail_id, inlined)
    head = '<div class="phead">%s<div class="pinfo"><div class="ptitle"><h3>%s</h3><span class="ptag">%s</span></div><div class="psub">%s</div></div></div>' % (
        avatar,
        esc(name),
        esc(block["source_label"]),
        _pmeta_html(block, detail_id),
    )
    any_cover = any(covers.get(item.id, "") and not item.hide_cover for item in block["items"])
    cards = [_render_card(item, covers, assets, zone_names, name, any_cover, inlined) for item in block["items"]]
    if not cards:
        cards = ['<p class="empty">暂无可显示的条目。</p>']
    blob = _search_blob(name, block["source_label"], " ".join(zone_names))
    return '<div class="person" data-identity="%s" data-search="%s">%s<div class="cards">%s</div></div>' % (
        esc(identity),
        blob,
        head,
        "".join(cards),
    )


def _render_section(section_id: str, title: str, blocks: List[str]) -> str:
    return '<section class="sec sec-zone" id="%s" data-sec="%s"><div class="sechead"><h2>%s</h2><span class="count">%d 位</span></div><div class="blockgrid">%s</div></section>' % (
        section_id,
        esc(title),
        esc(title),
        len(blocks),
        "".join(blocks),
    )


def _render_content(
    view: Dict[str, Any],
    covers: Dict[str, str],
    assets: Dict[str, str],
    avatars: Dict[str, str],
    detail_ids: Dict[str, str],
) -> Tuple[str, List[str]]:
    inlined: List[str] = []

    def block_html(block: Dict[str, Any], zone_names: List[str]) -> str:
        identity = str(block.get("identity") or "")
        return _render_block(block, covers, assets, zone_names, detail_ids.get(identity, ""), avatars, inlined)

    parts = [_render_hot(view)]
    if view.get("unclassified"):
        parts.append(
            _render_section("sec-follow", FOLLOW_TITLE, [block_html(block, page_data.zone_names_of(view, block["identity"])) for block in view["unclassified"]])
        )
    for index, zone in enumerate(view.get("zones") or []):
        parts.append(_render_section("sec-zone-%d" % (index + 1), zone["name"], [block_html(block, [zone["name"]]) for block in zone["blocks"]]))
    if view.get("empty"):
        parts.append('<section class="sec" id="sec-empty"><p class="empty">暂无数据。先运行 web-read 抓取，或回 1 生成今日简报。</p></section>')
    return ("\n".join(part for part in parts if part), inlined)


_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


def fill_template(template_text: str, replacements: Dict[str, str], error_cls: type = RenderError, label: str = "模板占位符未替换") -> str:
    """单遍替换模板占位符：只扫描模板原文，插入内容中的 {{...}} 原样保留、不再二次替换。"""

    def replace(match) -> str:
        token = match.group(0)
        if token not in replacements:
            raise error_cls("%s：%s" % (label, token))
        return replacements[token]

    return _PLACEHOLDER_RE.sub(replace, template_text)


def _page_meta(totals: Dict[str, int]) -> str:
    meta = "%d 条 · %d 位关注" % (totals["items"], totals["subjects"])
    if totals["zones"]:
        meta += " · %d 个分区" % totals["zones"]
    if totals["new"]:
        meta += " · 新增 %d" % totals["new"]
    return meta


def read_template(template_dir: Path, name: str, error_cls: type = RenderError) -> str:
    path = Path(template_dir) / name
    if not path.is_file():
        raise error_cls("模板缺失：assets/template/%s" % name)
    return path.read_text(encoding="utf-8")


def render_issue_html(
    view: Dict[str, Any],
    page_date: str,
    covers: Dict[str, str],
    assets: Dict[str, str],
    avatars: Dict[str, str],
    detail_ids_map: Dict[str, str],
    template_dir: Path,
    version: str,
) -> str:
    totals = view["totals"]
    content, inlined = _render_content(view, covers, assets, avatars, detail_ids_map)
    details = page_data.build_detail_payload(view, covers, avatars, detail_ids_map)
    extra_assets = {name: uri for name, uri in assets.items() if name not in inlined}
    data_text = page_data.json_for_script(page_data.page_data(view, details, extra_assets))
    if len(data_text.encode("utf-8")) > limits.PAGE_DATA_MAX_BYTES:
        raise RenderError("页面数据超过体积上限")
    footer = "每日社媒简报 %s · 单文件离线页面 · 数据来自本地 database/" % version
    replacements = {
        "{{PAGE_TITLE}}": esc("%s · 每日社媒简报" % page_date),
        "{{DATE}}": esc(page_date),
        "{{DATE_LABEL}}": esc(date_label(page_date)),
        "{{META}}": esc(_page_meta(totals)),
        "{{STATUS}}": _render_status(view["status"]),
        "{{TOC}}": _render_toc(view),
        "{{CONTENT}}": content,
        "{{FOOTER}}": esc(footer),
        "{{STYLE}}": read_template(template_dir, "style.css").strip(),
        "{{DATA}}": data_text,
        "{{UI_JS}}": read_template(template_dir, "ui.js").strip(),
        "{{APP_JS}}": read_template(template_dir, "app.js").strip(),
    }
    return fill_template(read_template(template_dir, "page.html"), replacements)


# ----------------------------- 全库搜索页 -----------------------------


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
        "src_label": source_label(item.source),
        "z": zones.get(owner, []) if owner else [],
        "p": time_label(item.published_at),
        "ps": safe_timestamp(item.published_at),
        "u": item.url,
        "pg": urllib.parse.quote(page_name) if page_name else "",
        "c": Path(item.cover_file).name if item.cover_file else "",
        "d": date_str,
    }


def newest_by_date(repo: Any) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for date_str, _sequence, name in repo.issue_files():
        mapping[date_str] = name
    return mapping


def build_index(config: Dict[str, Any], repo: Any, days: int = limits.INDEX_MAX_DAYS, cache: Optional[Dict[Any, Any]] = None, as_of: Optional[str] = None) -> Dict[str, Any]:
    from datetime import date, timedelta

    from domain import config_rules as config_mod
    from shared.time import date_minus_days

    days = max(1, int(days))
    if as_of:
        keep_from = (date.fromisoformat(as_of) - timedelta(days=days - 1)).isoformat()
        anchor = as_of
    else:
        keep_from = date_minus_days(days - 1)
        anchor = date.today().isoformat()
    enabled = {config_mod.person_identity_of(person) for person in config_mod.enabled_people(config)}
    pages = newest_by_date(repo)
    zones = _zones_map(config)
    rows = sorted(repo.scan_snapshots(), key=lambda row: (row["date"], row["sequence"]))
    winners: Dict[str, tuple] = {}
    snapshots = []
    for row in reversed(rows):
        if row["date"] < keep_from:
            continue
        if row["source"] != "douyin_hot" and row["key"] not in enabled:
            continue
        try:
            data = repo.load_snapshot(row["path"], cache)
        except Exception:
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
    entries = sorted(latest.values(), key=lambda row: (1 if row["ps"] != 0 else 0, row["ps"]), reverse=True)
    total = len(entries)
    kept = entries[: limits.INDEX_MAX_ITEMS]
    truncated = total > len(kept)
    dates = sorted({row["d"] for row in entries})
    return {
        "as_of": anchor,
        "days": days,
        "total": total,
        "kept": len(kept),
        "truncated": truncated,
        "from": dates[0] if dates else "",
        "to": dates[-1] if dates else "",
        "items": kept,
    }


def _search_data_json(index: Dict[str, Any], assets: Dict[str, str]) -> str:
    payload = {key: value for key, value in index.items() if key != "generated_at"}
    payload["assets"] = assets
    return page_data.json_for_script(payload)


def build_search_html(index: Dict[str, Any], template_dir: Path, repo: Any, assets: Dict[str, str], version: str) -> str:
    meta = "近 %d 天 · %d 条" % (index["days"], index["total"])
    if index["truncated"]:
        meta += "（索引上限 %d 条，已截断）" % limits.INDEX_MAX_ITEMS
    footer = "每日社媒简报 %s · 单文件离线搜索 · 索引来自 database/" % version
    newest = newest_by_date(repo)
    newest_name = newest.get(index["to"] or "") or ""
    if not newest_name:
        latest_issue = repo.newest_issue()
        newest_name = latest_issue[2] if latest_issue is not None else ""
    backlink = (
        '<a class="backlink" href="%s">← 打开 %s</a>' % (urllib.parse.quote(newest_name), esc(newest_name))
        if newest_name
        else ""
    )
    template_text = read_template(template_dir, "search.html", error_cls=SearchError)
    return fill_template(
        template_text,
        {
            "{{RANGE_LABEL}}": esc("%s 至 %s" % (index["from"], index["to"]) if index["from"] else "暂无数据"),
            "{{META}}": esc(meta),
            "{{FOOTER}}": esc(footer),
            "{{BACKLINK}}": backlink,
            "{{STYLE}}": read_template(template_dir, "style.css", error_cls=SearchError).strip(),
            "{{DATA}}": _search_data_json(index, assets),
            "{{UI_JS}}": read_template(template_dir, "ui.js", error_cls=SearchError).strip(),
            "{{SEARCH_JS}}": read_template(template_dir, "search.js", error_cls=SearchError).strip(),
        },
        error_cls=SearchError,
        label="搜索模板占位符未替换",
    )


def search_cover_names(index: Dict[str, Any]) -> List[str]:
    names: List[str] = []
    for row in index["items"]:
        name = str(row.get("c") or "")
        if name and name not in names:
            names.append(name)
    return names


def search_assets(index: Dict[str, Any], repo: Any) -> Dict[str, str]:
    return inline_named(search_cover_names(index), repo)