import json
import re
import unittest
import urllib.parse
from pathlib import Path
import support
item = support.make_item
class SearchTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        self.today = self.models.today_str()
        self.older = self.models.date_minus_days(1)
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'bilibili', 'name': '停用UP', 'uid': '1000002', 'enabled': False}, {'platform': 'rss', 'name': '示例订阅', 'url': 'https://example.com/feed', 'enabled': True}], zones=[{'name': '科技', 'members': ['bilibili:1000001']}])
        self.config = self.config_mod.load_config(self.root)
        self.rss_id = self.config_mod.person_identity_of([p for p in self.config['people'] if p['platform'] == 'rss'][0])
        for src, key, name, rows, dt in (
            ('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'a-0', 'bilibili', self.older)], self.older),
            ('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'a-1', 'bilibili', self.today)], self.today),
            ('bilibili', 'bilibili:1000002', '停用UP', [item(self.models, 'd-0', 'bilibili', self.today, owner='1000002')], self.today),
            ('rss', self.rss_id, '示例订阅', [item(self.models, 'r-0', 'rss', self.today, owner=self.rss_id)], self.today),
            ('douyin_hot', 'hot', '抖音热榜', [item(self.models, 'h-0', 'douyin_hot', self.today, owner='')], self.today),
        ):
            self.db.write_snapshot(src, key, name, rows, support.at_local(dt), self.root)
        self.page_name = '%s-第1期.html' % self.today
        (self.root / 'result').mkdir(parents=True, exist_ok=True)
        (self.root / 'result' / self.page_name).write_text('x', encoding='utf-8')
    def _index(self):
        return self.search.build_index(self.config, self.root)
    def _titles(self):
        return [e['t'] for e in self._index()['items']]
    def _search_file(self):
        return self.root / 'result' / self.search.SEARCH_FILE_NAME
    def _search_html(self):
        return self._search_file().read_text(encoding='utf-8-sig')
    def test_order_is_newest_first(self):
        stamps = [e['ps'] for e in self._index()['items']]
        self.assertTrue(stamps)
        self.assertEqual(stamps, sorted(stamps, reverse=True))
    def test_disabled_person_is_excluded(self):
        titles = self._titles()
        self.assertNotIn('标题 d-0', titles)
        self.assertIn('标题 a-1', titles)
    def test_removed_person_is_excluded(self):
        config = self.config_mod.load_config(self.root)
        self.config_mod.remove_person(config, self.rss_id)
        self.config_mod.save_config(config, self.root)
        titles = [e['t'] for e in self.search.build_index(self.config_mod.load_config(self.root), self.root)['items']]
        self.assertNotIn('标题 r-0', titles)
        self.assertIn('标题 a-1', titles)
    def test_old_data_is_excluded(self):
        old = self.models.date_minus_days(40)
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'old-0', 'bilibili', old)], support.at_local(old), self.root)
        self.assertNotIn('标题 old-0', self._titles())
    def test_zones_are_attached(self):
        found = [e for e in self._index()['items'] if e['t'] == '标题 a-1'][0]
        self.assertEqual(found['z'], ['科技'])
    def test_deep_link_uses_existing_page(self):
        found = [e for e in self._index()['items'] if e['t'] == '标题 a-1'][0]
        self.assertEqual(found['pg'], urllib.parse.quote(self.page_name))
        self.assertNotIn('..', found['pg'])
        self.assertTrue((self.root / 'result' / self.page_name).is_file())
    def test_script_tag_is_escaped(self):
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'x-0', 'bilibili', self.today, title='危险 </script><img src=x onerror=alert(1)>')], support.at_local(self.today), self.root)
        index = self._index()
        self.assertTrue(self.search.write_search_page(index, self.root)['ok'])
        html = self._search_html()
        self.assertNotIn('</script><img', html)
        self.assertIn('\\u003c/script\\u003e', html)
    def test_truncation_is_reported(self):
        self.limits.INDEX_MAX_ITEMS = 2
        index = self._index()
        self.assertTrue(index['truncated'])
        self.assertEqual(len(index['items']), 2)
        self.assertGreater(index['total'], 2)
    def test_refresh_writes_single_file(self):
        result = self.search.refresh(self.root)
        self.assertTrue(result['ok'] and result['changed'])
        self.assertEqual(result['name'], '全库搜索.html')
        self.assertEqual(sorted(p.name for p in (self.root / 'result').iterdir()), sorted([self.page_name, '全库搜索.html']))
        html = self._search_html()
        for tok in ('全库搜索', 'data-layout-group="search"', 'aria-label="搜索结果每行列数"', '<div class="colswitch" data-layout-group="search" role="group" aria-label="搜索结果每行列数"></div>', '打开 %s' % self.page_name, 'dailybrief-data', '<meta charset="utf-8">'):
            self.assertIn(tok, html)
        for tok in ('data-layout-group="hot"', 'data-layout-group="follow"', 'data-detail-target', 'src="http', 'url(http', '{{', '<link ', '<script src=', 'data.js', 'ui.js"', 'search.js"', 'style.css"'):
            self.assertNotIn(tok, html)
        self.assertIn("default-src 'none'; img-src data:", html)
        self.assertLess(html.index('dailybrief-data'), html.index('DailyBriefUI'))
        self.assertLess(html.index('DailyBriefUI'), html.index('全库搜索页：读取内联 JSON'))
        self.assertRegex(html, r'\.results\s*\{[^}]*repeat\(var\(--search-cols\)')
        for key in ('dailybrief-cols-hot-desktop', 'dailybrief-cols-hot-mobile', 'dailybrief-cols-follow-desktop', 'dailybrief-cols-follow-mobile', 'dailybrief-cols-search-desktop', 'dailybrief-cols-search-mobile', 'data-cols', 'btn.hidden=', 'removeAttribute(GROUPS[key].attr)'):
            self.assertIn(key, html)
        self.assertIn('.colswitch:empty', html)
        before = self._search_file().read_bytes()
        again = self.search.refresh(self.root)
        self.assertTrue(again['ok'])
        self.assertFalse(again['changed'])
        self.assertEqual(self._search_file().read_bytes(), before)
    def test_template_change_forces_rewrite(self):
        self.search.refresh(self.root)
        tpl = self.root / 'assets' / 'template' / 'style.css'
        tpl.write_text(tpl.read_text(encoding='utf-8') + '\n/* template-change */\n', encoding='utf-8')
        self.assertTrue(self.search.refresh(self.root)['changed'])
        self.assertIn('template-change', self._search_html())
    def test_write_failure_keeps_previous_file(self):
        self.search.refresh(self.root)
        before = self._search_file().read_bytes()
        tpl = self.root / 'assets' / 'template' / 'style.css'
        tpl.write_text(tpl.read_text(encoding='utf-8') + '\n/* changed-for-failure */\n', encoding='utf-8')
        original = self.paths.atomic_write_bytes
        self.paths.atomic_write_bytes = lambda path, data: (_ for _ in ()).throw(OSError('模拟写入失败'))
        try:
            with self.assertRaises(OSError):
                self.search.refresh(self.root)
        finally:
            self.paths.atomic_write_bytes = original
        self.assertEqual(self._search_file().read_bytes(), before)
        self.assertEqual(sorted(p.name for p in (self.root / 'result').iterdir()), sorted([self.page_name, '全库搜索.html']))
    def test_missing_file_is_recreated(self):
        self.search.refresh(self.root)
        self._search_file().unlink()
        again = self.search.refresh(self.root)
        self.assertTrue(again['ok'] and again['changed'])
        self.assertTrue(self._search_file().is_file())
        self.assertIn('全库搜索', self._search_html())
    def test_bad_timestamp_does_not_crash(self):
        bad = self.models.Item(id='bad-0', source='bilibili', title='标题 bad-0', summary='摘要 bad-0', url='https://example.com/bad-0', owner_id='1000001', published_at='not-a-date')
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [bad], support.at_local(self.today, 8), self.root)
        index = self._index()
        found = [e for e in index['items'] if e['t'] == '标题 bad-0']
        self.assertEqual((len(found), found[0]['ps'], index['items'][-1]['ps']), (1, 0, 0))
    def test_safe_timestamp_and_https_url(self):
        self.assertEqual(self.models.safe_timestamp('not-a-date'), 0)
        self.assertGreater(self.models.safe_timestamp('2026-06-10T12:00:00+08:00'), 0)
        self.assertEqual(self.models.https_url('http://example.com/a.jpg'), 'https://example.com/a.jpg')
        self.assertEqual(self.models.https_url('javascript:alert(1)'), '')
    def test_missing_timestamp_sorts_last(self):
        dated = self.models.Item(id='dated-new', source='bilibili', title='标题 dated-new', summary='摘要', url='https://example.com/dated-new', owner_id='1000001', published_at=support.at_local(self.today, 23))
        missing = self.models.Item(id='no-date', source='bilibili', title='标题 no-date', summary='摘要', url='https://example.com/no-date', owner_id='1000001', published_at='')
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [dated, missing], support.at_local(self.today, 23), self.root)
        index = self._index()
        found = {e['t']: e for e in index['items']}
        self.assertGreater(found['标题 dated-new']['ps'], 0)
        self.assertEqual((found['标题 no-date']['ps'], found['标题 no-date']['p'], index['items'][-1]['t']), (0, '', '标题 no-date'))
    def test_javascript_url_dropped_on_read(self):
        bad = self.models.Item(id='js-0', source='bilibili', title='标题 js-0', summary='摘要 js-0', url='javascript:alert(1)', owner_id='1000001', published_at=support.at_local(self.today, 8))
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [bad], support.at_local(self.today, 9), self.root)
        index = self._index()
        self.assertEqual([e for e in index['items'] if e['t'] == '标题 js-0'][0]['u'], '')
        self.assertTrue([e for e in index['items'] if e['t'] == '标题 a-1'][0]['u'].startswith('https://'))
    def test_layout_change_forces_rewrite_and_missing_layout_errors(self):
        self.search.refresh(self.root)
        tpl = self.root / 'assets' / 'template' / 'ui.js'
        tpl.write_text(tpl.read_text(encoding='utf-8') + '\n/* layout-change */\n', encoding='utf-8')
        self.assertTrue(self.search.refresh(self.root)['changed'])
        self.assertIn('layout-change', self._search_html())
        tpl.unlink()
        with self.assertRaises(self.search.SearchError):
            self.search.refresh(self.root)
    def test_search_cover_card_and_error_fallback(self):
        rows = [e for e in self._index()['items'] if e['t'] == '标题 a-1']
        self.assertEqual((len(rows), rows[0]['c']), (1, ''))
        self.search.refresh(self.root)
        html = self._search_html()
        for tok in ('UI.cardNode', 'placeholder:ph', 'UI.resolveAsset(rows[k][1].c)', 'colsNow()', 'data-search-cols', 'thumb.className="thumb is-empty"'):
            self.assertIn(tok, html)
    def test_search_covers_are_inlined(self):
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'search-cover.jpg').write_bytes(b'\xff\xd8\xff' + b'0' * 32)
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'c-0', 'bilibili', self.today, cover='covers/search-cover.jpg')], support.at_local(self.today, 9), self.root)
        result = self.search.refresh(self.root)
        self.assertEqual(result['covers'], 1)
        html = self._search_html()
        self.assertIn('"assets":{"search-cover.jpg":"data:image/jpeg;base64,', html)
        self.assertEqual(html.count('data:image/jpeg;base64,'), 1)
    def test_duplicate_ids_newest_snapshot_and_last_entry_win(self):
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'dup-0', 'bilibili', self.older, title='旧标题')], support.at_local(self.older, 9), self.root)
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'dup-0', 'bilibili', self.today, 10, title='新标题一'), item(self.models, 'dup-0', 'bilibili', self.today, 11, title='新标题二')], support.at_local(self.today, 10), self.root)
        index = self._index()
        rows = [e for e in index['items'] if e['t'].startswith(('旧标题', '新标题'))]
        self.assertEqual([e['t'] for e in rows], ['新标题二'])
        self.assertEqual((rows[0]['d'], rows[0]['pg']), (self.today, urllib.parse.quote(self.page_name)))
        self.assertEqual(index['total'], len(index['items']))
    def test_equal_timestamp_order_preserves_snapshot_order(self):
        stamp = support.at_local(self.today, 18)
        a = item(self.models, 'eq-1', 'bilibili', self.today, title='同刻一')
        b = item(self.models, 'eq-2', 'bilibili', self.today, title='同刻二')
        a.published_at = b.published_at = stamp
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [a, b], support.at_local(self.today, 19), self.root)
        index = self._index()
        sec = self.models.safe_timestamp(stamp)
        self.assertEqual([e['t'] for e in index['items'] if e['ps'] == sec], ['同刻一', '同刻二'])
    def test_placeholder_like_content_is_not_replaced(self):
        zone_name = '分区 {{DATA}}'
        self.config['zones'] = [{'name': zone_name, 'members': ['bilibili:1000001']}]
        self.config_mod.save_config(self.config, self.root)
        title = '搜索页 {{UI_JS}} 标题'
        summary = '摘要 {{SEARCH_JS}} 内容'
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item(self.models, 'tpl-0', 'bilibili', self.today, title=title, summary=summary)], support.at_local(self.today, 23), self.root)
        result = self.search.refresh(self.root)
        self.assertTrue(result['ok'])
        html = self._search_html()
        match = re.search(r'<script id="dailybrief-data" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(match)
        data = json.loads(match.group(1))
        row = [entry for entry in data['items'] if entry['t'] == title][0]
        self.assertEqual(row['s'], summary)
        self.assertEqual(row['z'], [zone_name])
        self.assertNotIn('DailyBrief 共享 UI', match.group(1))
    def test_search_template_unknown_placeholder_errors(self):
        tpl = self.root / 'assets' / 'template' / 'search.html'
        tpl.write_text(tpl.read_text(encoding='utf-8') + '\n{{NOT_A_REAL_KEY}}\n', encoding='utf-8')
        with self.assertRaises(self.search.SearchError):
            self.search.refresh(self.root)

if __name__ == '__main__':
    unittest.main()
