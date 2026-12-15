"""单文件渲染：每期只产出一个 HTML，样式、脚本、数据、图片全部内联。

产物形如 result/2026-12-15-第1期.html：
- CSS / JS / JSON 数据内联，图片以 data URI 内联，断网、file:// 直接可看；
- 页面卡片直接内联 data URI（无 JS 也能看图），详情里只传文件名，
  详情卡复用页面上同名 <img data-asset> 的 src，避免同一张图在 HTML 里出现两次。
"""
import html
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import compose
import config as config_mod
import limits
import paths
from media import plan_media
from models import Item, SOURCE_LABELS, time_label

WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
ISSUE_FILE_RE = paths.ISSUE_FILE_RE
HOT_TITLE = SOURCE_LABELS['douyin_hot']
FOLLOW_TITLE = '关注提醒'
TEMPLATE_FILES = ('page.html', 'style.css', 'ui.js', 'app.js')
BOM = b'\xef\xbb\xbf'


class RenderError(RuntimeError):
    pass


def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ''), quote=True)


def json_for_script(data: Any) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    return text.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def issue_file_name(date_str: str, sequence: int) -> str:
    return paths.issue_file_name(date_str, sequence)


def _date_label(date_str: str) -> str:
    try:
        parsed = datetime.strptime(date_str, '%Y-%m-%d').date()
        return '%s %s' % (date_str, WEEKDAYS[parsed.weekday()])
    except ValueError:
        return date_str


def _source_label(source: str) -> str:
    return SOURCE_LABELS.get(source, source or '来源')


def _search_blob(*parts: Any) -> str:
    return esc(' '.join((str(part) for part in parts if part)).lower())


def _link_html(url: str, title: str) -> str:
    if not url:
        return title
    return '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (esc(url), title)


def _render_status(status: List[Dict[str, str]]) -> str:
    chips = []
    for entry in status or []:
        text = str(entry.get('text') or '').strip()
        if not text:
            continue
        level = ' is-warn' if entry.get('level') == 'warn' else ''
        chips.append('<span class="status-chip%s">%s</span>' % (level, esc(text)))
    return ''.join(chips)


def _render_toc(view: Dict[str, Any]) -> str:
    links = []
    if view.get('hot'):
        links.append('<a href="#sec-hot">热榜</a>')
    if view.get('unclassified'):
        links.append('<a href="#sec-follow">关注</a>')
    for index, zone in enumerate(view.get('zones') or []):
        links.append('<a href="#sec-zone-%d">%s</a>' % (index + 1, esc(zone['name'])))
    if len(links) < 2:
        return ''
    return '<nav class="toc" aria-label="分区导航">%s</nav>' % ''.join(links)


def _img_html(name: str, assets: Dict[str, str], inlined: List[str], attrs: str = ' alt="" decoding="async"') -> str:
    """同一张图在 HTML 里只内联一次；再次出现只写 data-asset，由前端按名字复用，避免 base64 重复。"""
    if name not in inlined:
        inlined.append(name)
        return '<img src="%s" data-asset="%s"%s>' % (esc(assets[name]), esc(name), attrs)
    return '<img data-asset="%s"%s>' % (esc(name), attrs)


def _render_card(item: Item, covers: Dict[str, str], assets: Dict[str, str], zone_names: List[str], owner_name: str, placeholder: bool = False, inlined: Optional[List[str]] = None) -> str:
    title_html = _link_html(item.url, esc(item.title))
    meta = []
    if item.is_new:
        meta.append('<span class="badge-new">NEW</span>')
    meta.append('<span class="src">%s</span>' % esc(_source_label(item.source)))
    if item.author:
        meta.append('<span>%s</span>' % esc(item.author))
    if item.published_at:
        meta.append('<time>%s</time>' % esc(time_label(item.published_at)))
    name = covers.get(item.id, '') if not item.hide_cover else ''
    thumb = ''
    if name and name in assets:
        seen = inlined is not None and name in inlined
        # 重复出现：只留图位，前端按名复用；无脚本时退化成占位，不会出现破图
        thumb = '<div class="thumb%s">%s</div>' % (' is-empty' if seen else '', _img_html(name, assets, inlined if inlined is not None else []))
    elif placeholder:
        # 同排有封面时补一个等高占位，两张卡片的版式完全对称
        thumb = '<div class="thumb is-empty" aria-hidden="true"></div>'
    blob = _search_blob(item.title, item.summary, item.author, owner_name, _source_label(item.source), ' '.join(zone_names))
    attrs = ' data-id="%s" data-search="%s"' % (esc(item.id), blob)
    return '<article class="card"%s>%s<div class="body"><h4>%s</h4><p>%s</p><div class="meta">%s</div></div></article>' % (attrs, thumb, title_html, esc(item.summary), ''.join(meta))


def _render_hot(view: Dict[str, Any]) -> str:
    hot = view.get('hot')
    if not hot:
        return ''
    cards = []
    for index, item in enumerate(hot['items']):
        title = _link_html(item.url, esc(item.title))
        blob = _search_blob(item.title, item.author, HOT_TITLE)
        cards.append('<article class="hotitem%s" data-id="%s" data-search="%s"><span class="rank">%d</span><h3>%s</h3></article>' % (' top' if index < 3 else '', esc(item.id), blob, index + 1, title))
    hot_date = str(hot.get('date') or '')
    day = hot_date[5:] if len(hot_date) >= 10 else hot_date
    stale_class = ' is-stale' if hot.get('stale') else ''
    return '<section class="sec%s" id="sec-hot" data-sec="%s"><div class="sechead"><h2>%s<span class="hdate">%s</span></h2><span class="count">%d 条</span></div><div class="hotlist">%s</div></section>' % (stale_class, esc(HOT_TITLE), esc(HOT_TITLE), esc(day), len(cards), ''.join(cards))


def _avatar_initial(name: Any) -> str:
    compact = ''.join(str(name or '').split())
    if not compact:
        return '?'
    first = compact[0]
    if 'a' <= first <= 'z':
        first = first.upper()
    return first


def _avatar_visual(name: Any, asset_name: str, assets: Dict[str, str], inlined: Optional[List[str]] = None) -> str:
    if asset_name and asset_name in assets:
        return _img_html(asset_name, assets, inlined if inlined is not None else [], ' class="avatar-img" alt="" decoding="async"')
    return '<span class="avatar-fallback" aria-hidden="true">%s</span>' % esc(_avatar_initial(name))


def _avatar_button(name: Any, asset_name: str, assets: Dict[str, str], total: int, detail_id: str, inlined: Optional[List[str]] = None) -> str:
    label = '查看 %s 的全部 %d 条' % (str(name or ''), int(total))
    return '<button type="button" class="avatar avatar-btn" data-detail-target="%s" aria-label="%s" title="查看全部条目">%s</button>' % (esc(detail_id), esc(label), _avatar_visual(name, asset_name, assets, inlined))


def _pmeta_html(block: Dict[str, Any], detail_id: str) -> str:
    total = int(block.get('total', len(block.get('items') or [])) or 0)
    parts = []
    freshness = str(block.get('freshness') or '')
    if freshness:
        stale_class = ' stale' if block.get('stale') else ''
        parts.append('<span class="pmeta%s">%s</span>' % (stale_class, esc(freshness)))
    if total > 0 and detail_id:
        parts.append('<button type="button" class="pall" data-detail-target="%s">全部 %d 条</button>' % (esc(detail_id), total))
    elif total > 0:
        parts.append('<span class="pall">全部 %d 条</span>' % total)
    if not parts:
        parts.append('<span class="pmeta">暂无条目</span>')
    return ''.join(parts)


def _render_block(block: Dict[str, Any], covers: Dict[str, str], assets: Dict[str, str], zone_names: List[str], detail_id: str, avatars: Dict[str, str], inlined: Optional[List[str]] = None) -> str:
    identity = str(block.get('identity') or '')
    name = str(block.get('name') or identity)
    total = int(block.get('total', len(block.get('items') or [])) or 0)
    avatar = _avatar_button(name, avatars.get(identity, ''), assets, total, detail_id, inlined)
    head = '<div class="phead">%s<div class="pinfo"><div class="ptitle"><h3>%s</h3><span class="ptag">%s</span></div><div class="psub">%s</div></div></div>' % (avatar, esc(name), esc(block['source_label']), _pmeta_html(block, detail_id))
    any_cover = any(covers.get(item.id, '') and not item.hide_cover for item in block['items'])
    cards = [_render_card(item, covers, assets, zone_names, name, any_cover, inlined) for item in block['items']]
    if not cards:
        cards = ['<p class="empty">暂无可显示的条目。</p>']
    blob = _search_blob(name, block['source_label'], ' '.join(zone_names))
    return '<div class="person" data-identity="%s" data-search="%s">%s<div class="cards">%s</div></div>' % (esc(identity), blob, head, ''.join(cards))


def _zone_names_of(view: Dict[str, Any], identity: str) -> List[str]:
    return list((view.get('zones_of') or {}).get(identity, []))


def _render_section(section_id: str, title: str, blocks: List[str]) -> str:
    return '<section class="sec sec-zone" id="%s" data-sec="%s"><div class="sechead"><h2>%s</h2><span class="count">%d 位</span></div><div class="blockgrid">%s</div></section>' % (section_id, esc(title), esc(title), len(blocks), ''.join(blocks))


def _detail_ids(view: Dict[str, Any]) -> Dict[str, str]:
    ids: Dict[str, str] = {}
    for index, block in enumerate(view.get('blocks') or []):
        identity = str(block.get('identity') or '')
        if identity and identity not in ids:
            ids[identity] = 'detail-%d' % index
    return ids


def build_detail_payload(view: Dict[str, Any], covers: Dict[str, str], avatars: Dict[str, str], detail_ids: Dict[str, str]) -> Dict[str, Any]:
    """按身份生成唯一详情载荷：同一 UP 出现在多个分区时共用同一份数据。"""
    payload: Dict[str, Any] = {}
    limit = max(0, int(limits.DETAIL_ITEMS_MAX))
    for block in compose.iter_ordered_blocks(view):
        identity = str(block.get('identity') or '')
        detail_id = detail_ids.get(identity)
        if not identity or not detail_id or detail_id in payload:
            continue
        all_items = list(block.get('all_items') or block.get('items') or [])
        total = int(block.get('total', len(all_items)) or 0)
        shown = all_items[:limit]
        payload[detail_id] = {
            'n': str(block.get('name') or identity),
            's': block.get('source_label') or '',
            't': total,
            'a': avatars.get(identity, ''),
            'z': _zone_names_of(view, identity),
            'i': [{'i': item.id, 't': item.title, 's': item.summary, 'u': item.url, 'r': _source_label(item.source), 'a': item.author, 'p': time_label(item.published_at) if item.published_at else '', 'n': 1 if item.is_new else 0, 'c': covers.get(item.id, '') if not item.hide_cover else ''} for item in shown],
        }
    return payload


def _render_content(view: Dict[str, Any], covers: Dict[str, str], assets: Dict[str, str], avatars: Dict[str, str], detail_ids: Dict[str, str]) -> Tuple[str, List[str]]:
    inlined: List[str] = []

    def block_html(block: Dict[str, Any], zone_names: List[str]) -> str:
        identity = str(block.get('identity') or '')
        return _render_block(block, covers, assets, zone_names, detail_ids.get(identity, ''), avatars, inlined)

    parts = [_render_hot(view)]
    if view.get('unclassified'):
        parts.append(_render_section('sec-follow', FOLLOW_TITLE, [block_html(block, _zone_names_of(view, block['identity'])) for block in view['unclassified']]))
    for index, zone in enumerate(view.get('zones') or []):
        parts.append(_render_section('sec-zone-%d' % (index + 1), zone['name'], [block_html(block, [zone['name']]) for block in zone['blocks']]))
    if view.get('empty'):
        parts.append('<section class="sec" id="sec-empty"><p class="empty">暂无数据。先在对话里运行 fetch 抓取，或回 1 生成今日简报。</p></section>')
    return ('\n'.join((part for part in parts if part)), inlined)


def next_sequence(date_str: str, base: Optional[Path] = None) -> int:
    folder = paths.result_dir(base)
    highest = 0
    if folder.exists():
        for child in folder.iterdir():
            match = ISSUE_FILE_RE.match(child.name)
            if not match or not child.is_file() or match.group(1) != date_str:
                continue
            highest = max(highest, int(match.group(2)))
    return highest + 1


_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


def fill_template(template_text: str, replacements: Dict[str, str], error_cls: type = RenderError, label: str = '模板占位符未替换') -> str:
    """单遍替换模板占位符：只扫描模板原文，插入内容中的 {{...}} 原样保留、不再二次替换。"""
    def replace(match) -> str:
        token = match.group(0)
        if token not in replacements:
            raise error_cls('%s：%s' % (label, token))
        return replacements[token]
    return _PLACEHOLDER_RE.sub(replace, template_text)


def _page_meta(totals: Dict[str, int]) -> str:
    meta = '%d 条 · %d 位关注' % (totals['items'], totals['subjects'])
    if totals['zones']:
        meta += ' · %d 个分区' % totals['zones']
    if totals['new']:
        meta += ' · 新增 %d' % totals['new']
    return meta


def _page_data(view: Dict[str, Any], details: Dict[str, Any], assets: Dict[str, str]) -> Dict[str, Any]:
    return {'date': view['date'], 'data_date': view['data_date'], 'totals': view['totals'], 'status': [entry.get('text', '') for entry in view['status']], 'details': details, 'assets': assets}


def _read_template(template_dir: Path, name: str) -> str:
    path = template_dir / name
    if not path.is_file():
        raise RenderError('模板缺失：assets/template/%s' % name)
    return path.read_text(encoding='utf-8')


def _render_issue_html(view: Dict[str, Any], page_date: str, covers: Dict[str, str], assets: Dict[str, str], avatars: Dict[str, str], detail_ids: Dict[str, str], template_dir: Path, base: Optional[Path]) -> str:
    totals = view['totals']
    content, inlined = _render_content(view, covers, assets, avatars, detail_ids)
    details = build_detail_payload(view, covers, avatars, detail_ids)
    extra_assets = {name: uri for name, uri in assets.items() if name not in inlined}
    page_data = _page_data(view, details, extra_assets)
    data_text = json_for_script(page_data)
    if len(data_text.encode('utf-8')) > limits.PAGE_DATA_MAX_BYTES:
        raise RenderError('页面数据超过体积上限')
    footer = '每日社媒简报 %s · 单文件离线页面 · 数据来自本地 database/' % paths.version(base)
    replacements = {
        '{{PAGE_TITLE}}': esc('%s · 每日社媒简报' % page_date),
        '{{DATE}}': esc(page_date),
        '{{DATE_LABEL}}': esc(_date_label(page_date)),
        '{{META}}': esc(_page_meta(totals)),
        '{{STATUS}}': _render_status(view['status']),
        '{{TOC}}': _render_toc(view),
        '{{CONTENT}}': content,
        '{{FOOTER}}': esc(footer),
        '{{STYLE}}': _read_template(template_dir, 'style.css').strip(),
        '{{DATA}}': data_text,
        '{{UI_JS}}': _read_template(template_dir, 'ui.js').strip(),
        '{{APP_JS}}': _read_template(template_dir, 'app.js').strip(),
    }
    return fill_template(_read_template(template_dir, 'page.html'), replacements)


def build_page(config: Dict[str, Any], page_date: str, base: Optional[Path] = None, index: Optional[Dict[Any, Any]] = None, cache: Optional[Dict[Any, Any]] = None) -> Dict[str, Any]:
    template_dir = paths.template_dir(base)
    for name in TEMPLATE_FILES:
        _read_template(template_dir, name)
    view = compose.build_view(config, page_date, base, index=index, cache=cache)
    enabled = bool((config.get('settings') or {}).get(config_mod.SETTING_COVERS, True))
    media_plan = plan_media(view, base, covers_enabled=enabled)
    covers, avatars, assets = (media_plan['covers'], media_plan['avatars'], media_plan['assets'])
    stats = media_plan['stats']
    if stats['covers'].get('skipped_page'):
        view['status'].append({'level': 'warn', 'text': '本期封面超过体积上限，%d 张改为文字卡' % stats['covers']['skipped_page']})
    detail_ids = _detail_ids(view)
    html_text = _render_issue_html(view, page_date, covers, assets, avatars, detail_ids, template_dir, base)
    payload = BOM + html_text.encode('utf-8')
    if len(payload) > limits.PAGE_HTML_MAX_BYTES:
        raise RenderError('页面超过体积上限（%d 字节 > %d）' % (len(payload), limits.PAGE_HTML_MAX_BYTES))
    seq = next_sequence(page_date, base)
    name = issue_file_name(page_date, seq)
    result_dir = paths.result_dir(base)
    result_dir.mkdir(parents=True, exist_ok=True)
    target = result_dir / name
    if target.exists():
        raise RenderError('目标文件已存在：%s' % name)
    paths.atomic_write_bytes(target, payload)
    return {
        'ok': True,
        'date': page_date,
        'sequence': seq,
        'name': name,
        'file': str(target),
        'bytes': len(payload),
        'items': view['totals']['items'],
        'covers': stats['covers']['used'],
        'cover_stats': stats['covers'],
        'avatars': stats['avatars']['used'],
        'avatar_stats': stats['avatars'],
        'image_bytes': stats['bytes'],
        'detail_image_bytes': stats.get('detail_bytes', 0),
        'resized': stats['resized'],
        'empty': view['empty'],
        'data_date': view['data_date'],
    }


def page_files(base: Optional[Path] = None) -> List[Dict[str, Any]]:
    folder = paths.result_dir(base)
    rows: List[Dict[str, Any]] = []
    if not folder.exists():
        return rows
    for child in folder.iterdir():
        match = ISSUE_FILE_RE.match(child.name)
        if not match or not child.is_file() or child.is_symlink():
            continue
        rows.append({'name': child.name, 'date': match.group(1), 'sequence': int(match.group(2)), 'path': child})
    rows.sort(key=lambda row: (row['date'], row['sequence']))
    return rows


def newest_by_date(base: Optional[Path] = None) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for row in page_files(base):
        mapping[row['date']] = row['name']
    return mapping
