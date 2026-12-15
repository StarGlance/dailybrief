import json
import re
import unittest
from pathlib import Path
import support
def _css_rules(css):
    text = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    rules = []
    def parse(block, ctx):
        i = 0
        while True:
            op = block.find('{', i)
            if op < 0:
                break
            head = block[i:op].strip()
            depth, j = 1, op + 1
            while j < len(block) and depth:
                depth += block[j] == '{'
                depth -= block[j] == '}'
                j += 1
            body = block[op + 1:j - 1]
            if head.startswith('@'):
                if head.startswith(('@media', '@supports', '@container', '@keyframes')):
                    parse(body, ctx + (head,))
            elif not any(c.startswith('@keyframes') for c in ctx):
                sels = [s.strip() for s in head.split(',') if s.strip()]
                decls = [(p.strip().lower(), v.strip()) for p, v in (part.split(':', 1) for part in body.split(';') if ':' in part)]
                rules.append((ctx, sels, decls))
            i = j
    parse(text, ())
    return rules
def _has(rules, selector, prop, value=None, context=None, exact=None):
    for ctx, sels, decls in rules:
        if selector not in sels or (exact is not None and ctx != exact) or (context is not None and not any(context in c for c in ctx)):
            continue
        if any(n == prop and (value is None or value in v) for n, v in decls):
            return True
    return False
DATA_RE = re.compile(r'<script id="dailybrief-data" type="application/json">(.*?)</script>', re.S)
def _page_data(html):
    match = DATA_RE.search(html)
    assert match, '缺少内联数据块'
    return json.loads(match.group(1))
def _read(path):
    return Path(path).read_text(encoding='utf-8')
item = support.make_item
class RenderTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'rss', 'name': '示例订阅', 'url': 'https://example.com/feed', 'enabled': True}], zones=[{'name': '科技', 'members': ['bilibili:1000001']}])
        self.config = self.config_mod.load_config(self.root)
    def _rss_id(self):
        return self.config_mod.person_identity_of([p for p in self.config['people'] if p['platform'] == 'rss'][0])
    def _seed(self):
        rss = self._rss_id()
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'a-0', 'bilibili', '2026-06-10', 13), item(self.models, 'a-1', 'bilibili', '2026-06-10', 12)], '2026-06-10', 12)
        support.seed_person_snapshot(self.db, self.root, 'rss', rss, '示例订阅', [item(self.models, 'r-0', 'rss', '2026-06-10', 9, owner=rss)], '2026-06-10', 12)
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-0', 'douyin_hot', '2026-06-10', 10, owner='')], '2026-06-10', 12)
    def _build(self, date='2026-06-10'):
        return self.render.build_page(self.config, date, self.root)
    def _html(self, page):
        return _read(page['file'])
    def test_single_file_has_no_external_reference(self):
        self._seed()
        page = self._build()
        raw = Path(page['file']).read_bytes()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'), '文件应带 UTF-8 BOM，避免部分浏览器按本地编码解析')
        html = raw.decode('utf-8-sig')
        self.assertEqual(page['name'], '2026-06-10-第1期.html')
        self.assertTrue(Path(page['file']).is_file())
        self.assertEqual(sorted(p.name for p in (self.root / 'result').iterdir()), ['2026-06-10-第1期.html'])
        self.assertNotIn('{{', html)
        for tok in ('抖音热榜', '示例UP主', '示例订阅', '科技', '关注提醒'):
            self.assertIn(tok, html)
        for bad in ('<link ', '<script src=', 'src="http', 'url(http', 'images/', 'data.js', 'ui.js"', 'app.js"', 'style.css"', '@import'):
            self.assertNotIn(bad, html)
        self.assertIn('<meta charset="utf-8">', html)
        self.assertIn("img-src data:", html)
        self.assertIn('<style>', html)
        self.assertEqual(html.count('<script'), 3)
    def test_page_data_and_details(self):
        self._seed()
        data = _page_data(self._html(self._build()))
        self.assertEqual(set(data), {'date', 'data_date', 'totals', 'status', 'details', 'assets'})
        self.assertEqual(set(data['details']), {'detail-0', 'detail-1'})
        self.assertEqual(data['details']['detail-0']['n'], '示例UP主')
        self.assertEqual(set(data['details']['detail-0']), {'n', 's', 't', 'a', 'z', 'i'})
    def test_not_fetched_block_is_labelled_truthfully(self):
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'a-0', 'bilibili', '2026-06-09', 13)], '2026-06-09')
        html = self._html(self._build())
        self.assertIn('数据截至 06-09 · 今日未抓取', html)
        self.assertNotIn('没有更新', html)
    def test_cards_carry_data_id(self):
        self._seed()
        html = self._html(self._build())
        self.assertIn('data-id="a-0"', html)
        self.assertIn('data-id="h-0"', html)
        self.assertIn('data-id', html)
        self.assertIn('countDistinct', html)
    def test_person_name_is_searchable(self):
        self._seed()
        html = self._html(self._build())
        self.assertRegex(html, r'data-search="[^"]*示例订阅')
    def test_stale_hot_is_labelled(self):
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-0', 'douyin_hot', '2026-06-09', 10, owner='')], '2026-06-09')
        html = self._html(self._build())
        for tok in ('is-stale', 'class="hdate">06-09<', '热榜今日未取到'):
            self.assertIn(tok, html)
    def test_sequence_increments(self):
        self._seed()
        first, second = self._build(), self._build()
        self.assertEqual((first['sequence'], second['sequence']), (1, 2))
        self.assertEqual((first['name'], second['name']), ('2026-06-10-第1期.html', '2026-06-10-第2期.html'))
        self.assertEqual(sorted(p.name for p in (self.root / 'result').iterdir()), ['2026-06-10-第1期.html', '2026-06-10-第2期.html'])
    def test_second_date_restarts_sequence(self):
        self._seed()
        support.seed_hot_snapshot(self.db, self.root, [item(self.models, 'h-9', 'douyin_hot', '2026-06-11', 10, owner='')], '2026-06-11', 12)
        self.assertEqual(self._build('2026-06-10')['name'], '2026-06-10-第1期.html')
        self.assertEqual(self._build('2026-06-11')['name'], '2026-06-11-第1期.html')
        self.assertEqual([row['name'] for row in self.render.page_files(self.root)], ['2026-06-10-第1期.html', '2026-06-11-第1期.html'])
        self.assertEqual(self.render.newest_by_date(self.root), {'2026-06-10': '2026-06-10-第1期.html', '2026-06-11': '2026-06-11-第1期.html'})
    def test_empty_database_still_builds(self):
        page = self._build()
        self.assertTrue(page['empty'])
        self.assertIn('暂无数据', self._html(page))
    def test_unfilled_placeholder_is_an_error(self):
        tpl = self.root / 'assets' / 'template' / 'page.html'
        tpl.write_text(tpl.read_text(encoding='utf-8') + '\n{{NOT_A_REAL_KEY}}\n', encoding='utf-8')
        with self.assertRaises(self.render.RenderError):
            self._build()
    def test_missing_template_is_an_error(self):
        (self.root / 'assets' / 'template' / 'app.js').unlink()
        with self.assertRaises(self.render.RenderError):
            self._build()
    def test_missing_ui_script_is_an_error(self):
        (self.root / 'assets' / 'template' / 'ui.js').unlink()
        with self.assertRaises(self.render.RenderError):
            self._build()
    def test_existing_issue_is_never_overwritten(self):
        self._seed()
        first = self._build()
        (self.root / 'result' / '2026-06-10-第1期.html').write_text('占位', encoding='utf-8')
        second = self._build()
        self.assertEqual(_read(first['file']), '占位')
        self.assertEqual(second['name'], '2026-06-10-第2期.html')
        self.assertIn('示例UP主', _read(second['file']))
    def test_write_failure_leaves_no_partial_file(self):
        self._seed()
        original = self.paths.atomic_write_bytes
        self.paths.atomic_write_bytes = lambda path, data: (_ for _ in ()).throw(OSError('模拟写入失败'))
        try:
            with self.assertRaises(OSError):
                self._build()
        finally:
            self.paths.atomic_write_bytes = original
        self.assertEqual(list((self.root / 'result').iterdir()), [])
    def test_cover_budget_degrades_to_text_cards(self):
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        for n in ('a.jpg', 'b.jpg'):
            (covers / n).write_bytes(b'\xff\xd8\xff' + b'0' * 32)
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'a-0', 'bilibili', '2026-06-10', 13, cover='covers/a.jpg'), item(self.models, 'a-1', 'bilibili', '2026-06-10', 12, cover='covers/b.jpg')], '2026-06-10', 20)
        old = self.limits.COVER_MAX_PER_PAGE
        self.limits.COVER_MAX_PER_PAGE = 1
        try:
            page = self._build()
        finally:
            self.limits.COVER_MAX_PER_PAGE = old
        html = self._html(page)
        self.assertEqual((page['cover_stats']['skipped'], page['cover_stats']['skipped_page'], page['covers']), (1, 1, 1))
        self.assertIn('封面超过体积上限', html)
        self.assertEqual((html.count('<div class="thumb'), html.count('class="thumb is-empty"')), (2, 1))
        last = _page_data(html)['details']['detail-0']['i'][1]
        self.assertEqual((last['i'], last['c']), ('a-1', ''))
    def test_images_are_inlined_and_deduplicated(self):
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        for n in ('one.jpg', 'two.jpg', 'three.jpg'):
            (covers / n).write_bytes(b'\xff\xd8\xff' + b'0' * 32)
        rows = [item(self.models, 'd-2', 'bilibili', '2026-06-10', 13, cover='covers/one.jpg'), item(self.models, 'd-1', 'bilibili', '2026-06-10', 12, cover='covers/two.jpg'), item(self.models, 'd-0', 'bilibili', '2026-06-10', 11, cover='covers/three.jpg')]
        self.config['people'] = [{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}]
        self.config['zones'] = []
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', rows, '2026-06-10', 20)
        page = self._build()
        html = self._html(page)
        data = _page_data(html)
        self.assertEqual(page['covers'], 3)
        self.assertEqual(html.count('src="data:image/jpeg;base64,'), 2)
        self.assertEqual(sorted(data['assets']), ['three.jpg'])
        self.assertEqual([e['c'] for e in data['details']['detail-0']['i']], ['one.jpg', 'two.jpg', 'three.jpg'])
        self.assertEqual(html.count('data-asset="one.jpg"'), 1)
        self.assertLessEqual(page['image_bytes'], self.limits.PAGE_MAX_IMAGE_BYTES)
        old = self.limits.COVER_MAX_PER_PAGE
        self.assertEqual(old, 60)
        self.limits.COVER_MAX_PER_PAGE = 2
        try:
            page2 = self._build()
        finally:
            self.limits.COVER_MAX_PER_PAGE = old
        html2 = self._html(page2)
        self.assertEqual(page2['covers'], 2)
        self.assertEqual([e['c'] for e in _page_data(html2)['details']['detail-0']['i']], ['one.jpg', 'two.jpg', ''])
        self.assertEqual((page2['cover_stats']['skipped_page'], page2['cover_stats']['skipped_detail']), (0, 1))
        self.assertNotIn('封面超过体积上限', html2)
    def test_detail_covers_use_separate_budget(self):
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        for n in ('p1.jpg', 'p2.jpg', 'd1.jpg', 'd2.jpg'):
            (covers / n).write_bytes(b'\xff\xd8\xff' + b'0' * 4096)
        rows = [item(self.models, 'd-2', 'bilibili', '2026-06-10', 13, cover='covers/p1.jpg'), item(self.models, 'd-1', 'bilibili', '2026-06-10', 12, cover='covers/p2.jpg'), item(self.models, 'd-0', 'bilibili', '2026-06-10', 11, cover='covers/d1.jpg'), item(self.models, 'd-3', 'bilibili', '2026-06-10', 10, cover='covers/d2.jpg')]
        self.config['people'] = [{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}]
        self.config['zones'] = []
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', rows, '2026-06-10', 20)
        page = self._build()
        html = self._html(page)
        self.assertEqual(page['covers'], 4)
        self.assertEqual(page['cover_stats']['skipped'], 0)
        self.assertLessEqual(page['image_bytes'], self.limits.PAGE_MAX_IMAGE_BYTES)
        self.assertLessEqual(page['detail_image_bytes'], self.limits.DETAIL_IMAGE_MAX_BYTES)
        self.assertNotIn('封面超过体积上限', html)
        old = self.limits.DETAIL_IMAGE_MAX_BYTES
        self.limits.DETAIL_IMAGE_MAX_BYTES = 1
        try:
            page2 = self._build()
        finally:
            self.limits.DETAIL_IMAGE_MAX_BYTES = old
        html2 = self._html(page2)
        self.assertEqual(page2['covers'], 2)
        self.assertEqual((page2['cover_stats']['skipped_page'], page2['cover_stats']['skipped_detail']), (0, 2))
        self.assertEqual([e['c'] for e in _page_data(html2)['details']['detail-0']['i']], ['p1.jpg', 'p2.jpg', '', ''])
        self.assertNotIn('封面超过体积上限', html2)
    def test_layout_controls_and_assets(self):
        self._seed()
        html = self._html(self._build())
        self.assertIn('data-layout-group="hot" role="group" aria-label="热榜每行条数"></div>', html)
        self.assertIn('data-layout-group="follow" role="group" aria-label="关注每行数量"></div>', html)
        for tok in ('dailybrief-cols-hot-desktop', 'dailybrief-cols-hot-mobile', 'dailybrief-cols-follow-desktop', 'dailybrief-cols-follow-mobile', 'dailybrief-cols-search-desktop', 'dailybrief-cols-search-mobile', 'max-width: 640px', 'data-hot-cols', 'data-follow-cols', 'data-search-cols', 'data-layout-max', 'data-cols', 'btn.hidden=', 'removeAttribute(GROUPS[key].attr)', 'aria-pressed', 'unit:{d:"位",m:"条"}'):
            self.assertIn(tok, html)
        self.assertLess(html.index('dailybrief-data'), html.index('DailyBriefUI'))
        compact = re.sub(r'\s+', ' ', html)
        for tok in ('repeat(var(--hot-cols),minmax(0,1fr))', 'repeat(var(--person-cols),minmax(0,1fr))', 'repeat(var(--search-cols),minmax(0,1fr))', '--hot-cols:4', '--person-cols:6', '--search-cols:4', '--wrap-max:1560px', '--wrap-max:2040px', 'html[data-hot-cols="6"]', 'html[data-follow-cols="6"]', 'html[data-search-cols="6"]', 'html[data-layout-max="4"]', '.blockgrid', '.person', '.person .cards', '@container person (max-width:380px)', '.colswitch:empty', 'html[data-follow-cols="2"] .person .cards'):
            self.assertIn(tok, compact, tok)
        self.assertIs(self.render.plan_media, self.media.plan_media)
    def _four(self):
        people = [{'platform': 'bilibili', 'name': 'UP%d' % i, 'uid': str(1000001 + i), 'enabled': True} for i in range(4)]
        support.write_config(self.root, people=people, zones=[{'name': '科技', 'members': ['bilibili:1000001', 'bilibili:1000002', 'bilibili:1000003']}, {'name': '生活', 'members': ['bilibili:1000001', 'bilibili:1000004']}])
        self.config = self.config_mod.load_config(self.root)
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'avatar1.jpg').write_bytes(b'\xff\xd8\xff' + b'a' * 32)
        for i in range(4):
            uid = str(1000001 + i)
            rows = [item(self.models, 'p%d-%d' % (i, n), 'bilibili', '2026-06-10', 9 + n, owner=uid) for n in range(4)]
            support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:%s' % uid, 'UP%d' % i, rows, '2026-06-10', 20, avatar_file='covers/avatar1.jpg' if i == 0 else '')
    def test_person_avatar_and_detail_view(self):
        self._four()
        page = self._build()
        html = self._html(page)
        data = _page_data(html)
        self.assertIn('<section class="sec sec-zone" id="sec-zone-1"', html)
        self.assertRegex(html, r'<section class="sec sec-zone"[^>]*><div class="sechead">.*?<div class="blockgrid">')
        self.assertEqual(html.count('class="person"'), 5)
        self.assertEqual(html.count('data-detail-target="detail-0"'), 4)
        for tok in ('class="avatar-img"', 'src="data:image/jpeg;base64,', 'data-asset="avatar1.jpg"', 'class="avatar-fallback"', '全部 4 条', '最新更新 06-10', 'class="pall" data-detail-target=', 'class="person" data-identity="bilibili:1000001"'):
            self.assertIn(tok, html)
        self.assertEqual(page['avatars'], 1)
        for tok in ('"detail-view"', '"dialog"', '"aria-modal"', '← 返回', 'data-detail-close', 'detail-card', 'detailCache', 'detail-person'):
            self.assertIn(tok, html)
        details = data['details']
        self.assertEqual(len(details), 4)
        first = details['detail-0']
        self.assertEqual((first['n'], first['s'], first['t'], first['a'], first['z']), ('UP0', 'B站', 4, 'avatar1.jpg', ['科技', '生活']))
        self.assertEqual([e['i'] for e in first['i']], ['p0-3', 'p0-2', 'p0-1', 'p0-0'])
        self.assertEqual(set(first['i'][0]), {'i', 't', 's', 'u', 'r', 'a', 'p', 'n', 'c'})
        self.assertEqual((first['i'][0]['t'], first['i'][0]['u'], first['i'][0]['r'], first['i'][0]['n']), ('标题 p0-3', 'https://example.com/p0-3', 'B站', 1))
        self.assertEqual((details['detail-1']['a'], details['detail-2']['a'], details['detail-3']['a']), ('', '', ''))
        self.assertNotIn('data-search', json.dumps(data, ensure_ascii=False))
        second = html[html.index('class="person"'):html.index('class="person"', html.index('class="person"') + 1)]
        self.assertEqual(second.count('data-search'), 3)
    def test_cross_zone_person_shares_one_detail(self):
        self._four()
        html = self._html(self._build())
        data = _page_data(html)
        zone1 = html[html.index('id="sec-zone-1"'):html.index('id="sec-zone-2"')]
        zone2 = html[html.index('id="sec-zone-2"'):]
        self.assertIn('data-detail-target="detail-0"', zone1)
        self.assertIn('data-detail-target="detail-0"', zone2)
        self.assertEqual(len(data['details']), 4)
        self.assertEqual(data['details']['detail-0']['z'], ['科技', '生活'])
    def test_detail_items_capped_at_twenty(self):
        rows = [item(self.models, 'c-%02d' % i, 'bilibili', '2026-06-10', title='标题 c-%02d' % i, summary='摘要 c-%02d' % i) for i in range(25)]
        for i, e in enumerate(rows):
            e.published_at = support.at_local('2026-06-10', 8, i)
        self.config['people'] = [{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}]
        self.config['zones'] = []
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', rows, '2026-06-10', 20)
        page = self._build()
        html = self._html(page)
        detail = _page_data(html)['details']['detail-0']
        self.assertEqual((detail['t'], len(detail['i'])), (25, 20))
        self.assertEqual([e['i'] for e in detail['i']], ['c-%02d' % i for i in range(24, 4, -1)])
        self.assertEqual(html[html.index('class="person"'):html.index('</main>')].count('<article class="card'), 2)
        self.assertEqual(page['items'], 2)
        self.assertIn('条 · 显示最新 ', html)
    def test_avatar_fallback_when_missing(self):
        self._seed()
        html = self._html(self._build())
        self.assertIn('class="avatar avatar-btn"', html)
        self.assertIn('class="avatar-fallback"', html)
        self.assertNotIn('missing.jpg', html)
        self.assertEqual(_page_data(html)['details']['detail-0']['a'], '')
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'a-0', 'bilibili', '2026-06-10', 13), item(self.models, 'a-1', 'bilibili', '2026-06-10', 12)], '2026-06-10', 12, avatar_file='covers/missing.jpg')
        page = self._build()
        html = self._html(page)
        self.assertEqual(page['avatars'], 0)
        self.assertIn('class="avatar-fallback"', html)
        self.assertNotIn('missing.jpg', html)
    def test_page_data_limit_and_script_escape(self):
        danger = '</script><img src=x onerror=alert(1)>'
        rows = [item(self.models, 'safe-1', 'bilibili', '2026-06-10', 13), item(self.models, 'safe-2', 'bilibili', '2026-06-10', 12), item(self.models, 'safe-3', 'bilibili', '2026-06-10', 11, title=danger)]
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '示例UP主', rows, '2026-06-10', 20)
        html = self._html(self._build())
        self.assertNotIn('</script><img', html)
        self.assertIn('\\u003c/script\\u003e', html)
        self.assertEqual(_page_data(html)['details']['detail-0']['i'][2]['t'], danger)
        old = self.limits.PAGE_DATA_MAX_BYTES
        self.limits.PAGE_DATA_MAX_BYTES = 80
        try:
            with self.assertRaises(self.render.RenderError):
                self._build()
        finally:
            self.limits.PAGE_DATA_MAX_BYTES = old
    def test_page_size_limit(self):
        self._seed()
        old = self.limits.PAGE_HTML_MAX_BYTES
        self.limits.PAGE_HTML_MAX_BYTES = 1024
        try:
            with self.assertRaises(self.render.RenderError):
                self._build()
        finally:
            self.limits.PAGE_HTML_MAX_BYTES = old
    def test_twenty_by_twenty_fixture_has_compact_initial_output(self):
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': 'UP%d' % i, 'uid': str(2000000 + i), 'enabled': True} for i in range(20)])
        config = self.config_mod.load_config(self.root)
        for i in range(20):
            uid = str(2000000 + i)
            rows = [self.models.Item(id='p%d-%02d' % (i, j), source='bilibili', title='标题 %d %d 测试内容' % (i, j), summary='摘要 %d %d 用于测量页面体积与渲染开销' % (i, j), url='https://example.com/p/%d/%d' % (i, j), owner_id=uid, author='UP%d' % i, published_at=support.at_local('2026-06-10', 8, j)) for j in range(20)]
            support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:' + uid, 'UP%d' % i, rows, '2026-06-10', 20)
        hot = [self.models.Item(id='h-%02d' % i, source='douyin_hot', title='热榜词 %d 测试标题内容' % i, summary='', url='https://www.douyin.com/search/%d' % i, published_at=support.at_local('2026-06-10', 10)) for i in range(30)]
        support.seed_hot_snapshot(self.db, self.root, hot, '2026-06-10', 9)
        page = self.render.build_page(config, '2026-06-10', self.root)
        html = self._html(page)
        self.assertEqual((html.count('class="detail-view"'), html.count('data-detail-target=')), (0, 40))
        details = _page_data(html)['details']
        self.assertEqual(len(details), 20)
        self.assertTrue(all(len(e['i']) == 20 for e in details.values()))
        self.assertLessEqual(page['bytes'], 200000)
    def test_apple_design_core_logic_and_no_copy(self):
        self._seed()
        html = self._html(self._build())
        search_js = (self.root / 'assets' / 'template' / 'search.js').read_text(encoding='utf-8')
        scripts = [html[html.index('/* DailyBrief 共享 UI'):html.index('/* DailyBrief 日期页')], html[html.index('/* DailyBrief 日期页'):html.index('</body>')], search_js]
        for script in scripts:
            for tok in ('setTimeout', 'setInterval', 'XMLHttpRequest', 'innerHTML', 'eval(', 'pointerdown', 'touchstart', 'location.href', 'document.write'):
                self.assertNotIn(tok, script)
            self.assertNotRegex(script, r'\bfetch\s*\(')
        self.assertIn('addEventListener("click"', scripts[0])
        self.assertIn('prefers-reduced-motion', scripts[0])
        for tok in ('UI.prefersReducedMotion()?"auto":"smooth"', 'node.style.scrollBehavior="auto"', 'detail-open', 'resolveAsset', 'hydrateImages'):
            self.assertIn(tok, html)
        self.assertNotRegex(html, r'<link[^>]+href="https?://')
        self.assertNotRegex(html, r'<img[^>]+src="https?://')
        rules = _css_rules(html)
        for sel, prop in (('.col-btn:active', 'transform'), (':focus-visible', 'outline'), ('#q:focus-visible', 'box-shadow'), ('.detail-id h2', 'letter-spacing')):
            self.assertTrue(_has(rules, sel, prop), (sel, prop))
        for tok in ('font-variant-numeric:tabular-nums', 'clamp(', 'rem', '-webkit-line-clamp:2'):
            self.assertIn(tok, html)
        self.assertNotIn('.mark-hl', html)
        self.assertNotIn('scroll-behavior:smooth', html)
        for sel in ('.col-btn', '.backbtn', '.avatar-btn'):
            self.assertTrue(_has(rules, sel, 'transition', 'none', 'prefers-reduced-motion:reduce'))
        for sel in ('.col-btn:active', '.backbtn:active', '.avatar-btn:active'):
            self.assertTrue(_has(rules, sel, 'transform', 'none', 'prefers-reduced-motion:reduce'))
        self.assertTrue(_has(rules, '.detail-view', 'animation', 'none', 'prefers-reduced-motion:reduce'))
        for sel in ('.searchbar', '.detail-head'):
            self.assertTrue(_has(rules, sel, 'background', 'var(--bg)', 'prefers-reduced-transparency:reduce'))
            self.assertTrue(_has(rules, sel, 'backdrop-filter', 'none', 'prefers-reduced-transparency:reduce'))
            self.assertTrue(_has(rules, sel, 'background', 'var(--bg)', exact=()))
            self.assertTrue(_has(rules, sel, 'background', 'var(--chrome)', '@supports (backdrop-filter:blur(1px))'))
        self.assertTrue(any('prefers-contrast:more' in c for ctx, _, _ in rules for c in ctx))
        self.assertTrue(_has(rules, '.colswitch', 'border-color', context='prefers-contrast:more'))
        self.assertTrue(_has(rules, '.col-btn[aria-pressed="true"]', 'outline', context='prefers-contrast:more'))
        self.assertTrue(any(any('@supports' in c and 'backdrop-filter' in c and 'blur(1px)' in c for c in ctx) for ctx, _, _ in rules))
        for ctx, sels, decls in rules:
            for prop, val in decls:
                if prop in ('backdrop-filter', '-webkit-backdrop-filter'):
                    self.assertTrue(set(sels).issubset({'.searchbar', '.detail-head'}))
                    if val != 'none':
                        self.assertTrue(any('@supports' in c for c in ctx))
                        self.assertIn('blur(', val)
        for sel in ('.card', '.hotitem', '.detail-view'):
            found = False
            for ctx, sels, decls in rules:
                if not any(sel == s or s.endswith(' ' + sel) for s in sels):
                    continue
                for prop, val in decls:
                    self.assertNotIn('backdrop-filter', prop)
                    if prop == 'background':
                        self.assertNotIn('rgba(', val)
                        self.assertNotIn('transparent', val)
                        found = True
            self.assertTrue(found, sel)
        # 盒子只有卡片与热榜条目：分区、人物块是扁平分组，不套盒子、不带底色
        for sel in ('.sec-zone', '.blockgrid', '.person', '.phead'):
            for ctx, sels, decls in rules:
                if sel not in sels:
                    continue
                for prop, val in decls:
                    self.assertNotIn(prop, ('background', 'border', 'box-shadow', 'backdrop-filter'), (sel, prop))
        self.assertTrue(_has(rules, '.cards', 'align-items', 'stretch'))
        self.assertTrue(_has(rules, '.card', 'display', 'flex'))
        self.assertTrue(_has(rules, '.card h4', 'min-height'))
        self.assertTrue(_has(rules, '.meta', 'margin-top', 'auto'))
        self.assertTrue(_has(rules, '.thumb', 'padding-top', '56.25%'))
    def test_placeholder_like_content_is_never_rescanned(self):
        corners = ['{{x}}', '{{DATA}}', '{{STYLE}}', '{{UI_JS}}', '{{APP_JS}}']
        rows = []
        for i in range(5):
            token = corners[i % len(corners)]
            rows.append(item(self.models, 'tpl-%d' % i, 'bilibili', '2026-06-10', 8 + i, title='标题 %s 第%d条' % (token, i), summary='摘要 %s 内容' % token, author='作者 %s' % token))
        self.config['people'] = [{'platform': 'bilibili', 'name': '关注 {{UI_JS}}', 'uid': '1000001', 'enabled': True}]
        self.config['zones'] = [{'name': '分区 {{DATA}}', 'members': ['bilibili:1000001']}]
        support.seed_person_snapshot(self.db, self.root, 'bilibili', 'bilibili:1000001', '关注 {{UI_JS}}', rows, '2026-06-10', 20)
        page = self._build()
        html = self._html(page)
        data = _page_data(html)
        detail = data['details']['detail-0']
        self.assertEqual(detail['n'], '关注 {{UI_JS}}')
        self.assertEqual(detail['z'], ['分区 {{DATA}}'])
        order = (4, 3, 2, 1, 0)
        self.assertEqual([row['t'] for row in detail['i']], [rows[k].title for k in order])
        self.assertEqual([row['s'] for row in detail['i']], [rows[k].summary for k in order])
        self.assertEqual(detail['i'][0]['a'], rows[4].author)
        self.assertIn('标题 {{UI_JS}} 第3条', html)
        match = re.search(r'<script id="dailybrief-data" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(match)
        self.assertNotIn('DailyBrief 共享 UI', match.group(1))
        self.assertNotIn('DailyBrief 日期页', match.group(1))
    def test_media_asset_rejects_spoofed_extension(self):
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'spoof.jpg').write_bytes(b'<html>not an image</html>')
        self.assertIsNone(self.media._asset('spoof.jpg', self.root, self.limits.COVER_TARGET, self.limits.COVER_INLINE_MAX_BYTES, {}))
        (covers / 'real.jpg').write_bytes(b'\xff\xd8\xff' + b'0' * 32)
        asset = self.media._asset('real.jpg', self.root, self.limits.COVER_TARGET, self.limits.COVER_INLINE_MAX_BYTES, {})
        self.assertIsNotNone(asset)
        self.assertTrue(asset[0].startswith('data:image/jpeg;base64,'))

if __name__ == '__main__':
    unittest.main()
