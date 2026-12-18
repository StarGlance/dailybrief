from __future__ import annotations
import json
import re
import unittest
from pathlib import Path
import support
class EndToEndTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'rss', 'name': '示例订阅', 'url': 'https://example.com/feed', 'enabled': True}], zones=[{'name': '科技', 'members': ['bilibili:1000001']}])
        self.stamp = support.today_at(8, 0)
        self._stub_network()
    def _stub_network(self):
        fetch = self.mods['fetch']
        def fake_json(url, headers, validator, budget):
            payload = support.fixture_json('bilibili.ok.json') if 'bilibili' in url else support.fixture_json('douyin_hot.ok.json')
            self.assertTrue(validator(payload))
            return payload
        def fake_text(url, headers, validator, budget):
            text = support.fixture('rss.ok.xml')
            self.assertTrue(validator(text))
            return text
        fetch.get_json = fake_json
        fetch.get_text = fake_text
        fetch._download_image = lambda url, folder, budget, max_bytes, kind: ('', '')
    def _fetch(self):
        fetch = self.mods['fetch']
        return fetch.run_fetch(self.root, now=self.stamp)
    def test_fetch_writes_three_source_trees(self):
        result = self._fetch()
        self.assertTrue(result['written'] >= 3, result)
        date = self.stamp[:10]
        hot = self.root / 'database' / '热榜' / date / '001.json'
        up = self.root / 'database' / 'up主' / '1000001' / date / '001.json'
        rss_files = list((self.root / 'database' / 'rss').glob('*/%s/001.json' % date))
        self.assertTrue(hot.is_file())
        self.assertTrue(up.is_file())
        self.assertEqual(len(rss_files), 1)
        payload = json.loads(up.read_text(encoding='utf-8'))
        self.assertEqual(payload['source'], 'bilibili')
        self.assertEqual(len(payload['items']), 3)
        self.assertTrue((self.root / 'database' / '_state.json').is_file())
    def test_build_produces_single_file(self):
        self._fetch()
        render = self.mods['render']
        config_mod = self.mods['config']
        config = config_mod.load_config(self.root)
        page = render.build_page(config, self.stamp[:10], self.root)
        target = Path(page['file'])
        self.assertEqual(page['name'], '%s-第1期.html' % self.stamp[:10])
        self.assertTrue(target.is_file())
        self.assertEqual([p.name for p in (self.root / 'result').iterdir()], [page['name']])
        raw = target.read_bytes()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        html = raw.decode('utf-8-sig')
        self.assertIn('每日社媒简报', html)
        self.assertIn('热榜第一词', html)
        self.assertIn('示例UP主', html)
        self.assertIn('科技', html)
        self.assertIn('关注提醒', html)
        self.assertNotIn('{{', html)
        for bad in ('<script src=', '<link ', 'src="http', 'url(http', 'images/', 'data.js'):
            self.assertNotIn(bad, html)
    def test_build_does_not_refresh_search_page(self):
        self._fetch()
        import commands
        payload = commands._build_payload(self.stamp[:10])
        self.assertTrue(payload['ok'])
        self.assertNotIn('search', payload)
        self.assertEqual([p.name for p in (self.root / 'result').iterdir()], ['%s-第1期.html' % self.stamp[:10]])
    def test_search_refresh_produces_single_file(self):
        self._fetch()
        render = self.mods['render']
        config = self.mods['config'].load_config(self.root)
        render.build_page(config, self.stamp[:10], self.root)
        search_info = self.mods['search'].refresh(self.root)
        self.assertTrue(search_info['ok'])
        target = self.root / 'result' / '全库搜索.html'
        self.assertTrue(target.is_file())
        html = target.read_text(encoding='utf-8-sig')
        self.assertIn('订阅文章一', html)
        self.assertIn('打开当天简报', html)
        self.assertIn('dailybrief-data', html)
        self.assertFalse((self.root / 'result' / 'index.html').exists())
    def test_build_command_scans_snapshots_once(self):
        self._fetch()
        import commands
        db = self.mods['database']
        calls = {'n': 0}
        original = db.scan_snapshots
        def counting(base=None):
            calls['n'] += 1
            return original(base)
        db.scan_snapshots = counting
        try:
            payload = commands._build_payload(self.stamp[:10])
        finally:
            db.scan_snapshots = original
        self.assertTrue(payload['ok'])
        self.assertEqual(calls['n'], 1)
    def test_build_reads_each_snapshot_once(self):
        self._fetch()
        db = self.mods['database']
        models = self.mods['models']
        yesterday = models.date_minus_days(1)
        old_item = models.Item(id='old-1', source='bilibili', title='历史条目', url='https://example.com/old-1', owner_id='1000001', published_at=support.at_local(yesterday, 9))
        db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [old_item], support.at_local(yesterday, 8), self.root)
        import commands
        calls = {'n': 0}
        original = db._read_snapshot
        def counting(path):
            calls['n'] += 1
            return original(path)
        db._read_snapshot = counting
        try:
            payload = commands._build_payload(self.stamp[:10])
        finally:
            db._read_snapshot = original
        files = db.scan_snapshots(self.root)
        self.assertTrue(payload['ok'])
        self.assertGreaterEqual(len(files), 4)
        self.assertEqual(calls['n'], len(files))
    def test_fetch_then_build_shares_parse_cache(self):
        db = self.mods['database']
        models = self.mods['models']
        yesterday = models.date_minus_days(1)
        old_item = models.Item(id='old-cache-1', source='bilibili', title='历史缓存条目', url='https://example.com/old-cache-1', owner_id='1000001', published_at=support.at_local(yesterday, 9))
        db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [old_item], support.at_local(yesterday, 8), self.root)
        import commands
        calls = {'n': 0}
        original = db._read_snapshot
        def counting(path):
            calls['n'] += 1
            return original(path)
        cache = {}
        db._read_snapshot = counting
        try:
            fetched = self.mods['fetch'].run_fetch(self.root, now=self.stamp, cache=cache)
            files = db.scan_snapshots(self.root)
            self.assertGreaterEqual(len(files), 4)
            self.assertEqual(calls['n'], len(files))
            payload = commands._build_payload(self.stamp[:10], cache=cache)
        finally:
            db._read_snapshot = original
        self.assertTrue(fetched['ok'])
        self.assertTrue(payload['ok'])
        self.assertEqual(calls['n'], len(files))
    def test_second_build_gets_next_sequence(self):
        self._fetch()
        render = self.mods['render']
        config = self.mods['config'].load_config(self.root)
        first = render.build_page(config, self.stamp[:10], self.root)
        second = render.build_page(config, self.stamp[:10], self.root)
        self.assertEqual(first['sequence'], 1)
        self.assertEqual(second['sequence'], 2)
        self.assertEqual((first['name'], second['name']), ('%s-第1期.html' % self.stamp[:10], '%s-第2期.html' % self.stamp[:10]))
    def test_new_badge_and_repeat_overwrite(self):
        database = self.mods['database']
        models = self.mods['models']
        original_now = models.now_iso
        models.now_iso = lambda: self.stamp
        try:
            first = self._fetch()
            snapshots_before = len(database.scan_snapshots(self.root))
            second = self._fetch()
        finally:
            models.now_iso = original_now
        self.assertEqual(len(database.scan_snapshots(self.root)), snapshots_before)
        self.assertTrue(second['overwritten'] >= 3, second)
        self.assertEqual(first['written'], second['written'])
if __name__ == '__main__':
    unittest.main()
