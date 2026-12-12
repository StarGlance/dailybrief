"""Render a ViewModel into a self-contained HTML file."""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Dict, List

from models import SOURCE_LABELS, Item, Section, ViewModel, parse_iso

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
TEMPLATE_PATH = ASSETS_DIR / "template.html"

FONT_STACKS = {
    "system": '-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif',
    "song": '"Songti SC","SimSun","Noto Serif CJK SC",serif',
    "hei": '"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif',
}
FONT_KEYS = {"系统": "system", "宋体": "song", "黑体": "hei"}
TOC_LABELS = {"following": "关注", "digest": "速览", "hot": "热榜", "search": "结果", "empty": "空"}
STATUS_LABELS = {"info": "提示", "warn": "注意", "error": "警告"}


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _source_label(source: str) -> str:
    return SOURCE_LABELS.get(source, source or "来源")


def _time_label(value: str) -> str:
    try:
        return parse_iso(value).astimezone().strftime("%m-%d %H:%M")
    except Exception:
        return (value or "")[:16]


def _safe_cover_data(value: str) -> str:
    text = str(value or "")
    if not text.startswith("data:image/"):
        return ""
    if len(text) > 300 * 1024:
        return ""
    return text


def _render_item(item: Item, layout: str) -> str:
    title = _esc(item.title)
    if item.url:
        title_html = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (_esc(item.url), title)
    else:
        title_html = title
    cover = _safe_cover_data(getattr(item, "cover_data", ""))
    cover_html = ""
    if layout != "list" and cover:
        cover_html = '<div class="item-cover"><img src="%s" alt="" loading="lazy" decoding="async"></div>' % _esc(cover)
    meta = []
    if getattr(item, "is_new", False):
        meta.append('<span class="badge-new">NEW</span>')
    meta.append('<span class="source">%s</span>' % _esc(_source_label(item.source)))
    if item.author:
        meta.append("<span>%s</span>" % _esc(item.author))
    if item.published_at:
        meta.append("<time>%s</time>" % _esc(_time_label(item.published_at)))
    summary = _esc(item.summary)
    klass = "item has-cover" if cover_html else "item"
    return (
        '<article class="%s">'
        "%s"
        '<div class="item-meta">%s</div>'
        "<h3>%s</h3>"
        "<p>%s</p>"
        "</article>" % (klass, cover_html, "".join(meta), title_html, summary)
    )


def _render_section(section: Section, layout: str) -> str:
    items_html = "".join(_render_item(item, layout) for item in section.items)
    if not items_html:
        items_html = '<div class="empty">这一栏暂时没有内容。</div>'
    note = '<div class="section-note">%s</div>' % _esc(section.note) if section.note else ""
    heading_id = "h-%s" % _esc(section.id)
    return (
        '<section class="section" id="%s" aria-labelledby="%s">'
        '<div class="section-head"><h2 id="%s">%s</h2><span class="count">%d 条</span></div>'
        "%s"
        '<div class="items">%s</div>'
        "</section>"
        % (_esc(section.id), heading_id, heading_id, _esc(section.title), len(section.items), note, items_html)
    )


def _render_statuses(statuses: List[Dict[str, str]]) -> str:
    rows = []
    for status in statuses or []:
        level = str(status.get("level") or "info")
        if level not in STATUS_LABELS:
            level = "info"
        text = str(status.get("text") or "").strip()
        if not text:
            continue
        rows.append(
            '<p class="status status--%s"><span class="status-k">%s</span>%s</p>'
            % (level, STATUS_LABELS[level], _esc(text))
        )
    return "".join(rows)


def _render_toc(sections: List[Section]) -> str:
    links = []
    for section in sections:
        if not section.items:
            continue
        label = TOC_LABELS.get(section.id, section.title[:6])
        links.append('<a href="#%s">%s</a>' % (_esc(section.id), _esc(label)))
    if len(links) < 2:
        return ""
    return '<nav class="toc" aria-label="分区导航">%s</nav>' % "".join(links)


def render_html(view_model: ViewModel, config: Dict[str, Any]) -> str:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    appearance = config.get("appearance") or {}
    theme = "light" if appearance.get("theme") in ("light", "浅色") else "dark"
    accent = appearance.get("accent") or "#5aa9ff"
    font_value = appearance.get("font", "system")
    font_key = FONT_KEYS.get(font_value, font_value)
    font = FONT_STACKS.get(font_key, FONT_STACKS["system"])
    columns = max(1, min(3, int(appearance.get("columns", 2) or 2)))
    layout = str(view_model.meta.get("layout", "standard"))
    if layout not in ("standard", "magazine", "list"):
        layout = "standard"
    sections_html = "".join(_render_section(section, layout) for section in view_model.sections)
    source_names = "、".join(_source_label(source) for source in view_model.meta.get("sources", []))
    meta = "%d 条" % view_model.meta.get("items", 0)
    new_count = int(view_model.meta.get("new", 0) or 0)
    if new_count:
        meta += " · 新增 %d" % new_count
    if source_names:
        meta += " · " + source_names
    kicker = {"daily": "DAILY BRIEF", "search": "DIRECTED SEARCH", "archive": "ARCHIVE"}.get(
        view_model.meta.get("kind"), "DAILY BRIEF"
    )
    replacements = {
        "{{THEME}}": theme,
        "{{ACCENT}}": _esc(accent),
        "{{FONT_STACK}}": font,
        "{{KICKER}}": kicker,
        "{{TITLE}}": _esc(view_model.title),
        "{{SUBTITLE}}": _esc(view_model.subtitle),
        "{{STATUSES}}": _render_statuses(getattr(view_model, "statuses", [])),
        "{{NOTICE}}": _esc(view_model.notice),
        "{{DATE}}": _esc(view_model.date),
        "{{META}}": _esc(meta),
        "{{TOC}}": _render_toc(view_model.sections),
        "{{LAYOUT}}": "layout-%s" % layout,
        "{{SECTIONS}}": sections_html,
        "{{FOOTER}}": _esc(view_model.footer),
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    template = template.replace("<body>", '<body style="--columns:%d">' % columns)
    return template
