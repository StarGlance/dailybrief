import json
import unittest
from pathlib import Path
from unittest import mock
import support
def make_items(models, prefix, count, date):
    return [support.make_item(models, '%s-%d' % (prefix, i), 'bilibili', date, 12 + i, title='%s 第 %d 条' % (prefix, i), summary='', url='https://example.com/%s/%d' % (prefix, i)) for i in range(count)]
class DatabaseTest(support.SkillTest):
    def _write(self, items, date, hour=8):
        return self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', items, support.at_local(date, hour), self.root)
    def _raw(self, path):
        return json.loads(Path(path).read_text(encoding='utf-8'))
    def test_same_content_overwrites_same_file(self):
        first = self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 8)
        second = self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 9)
        self.assertEqual((first['path'], second['path'], first['overwritten'], second['overwritten']), (second['path'], first['path'], False, True))
        self.assertEqual([i.name for i in (self.root / 'database' / 'up主' / '1000001' / '2026-06-10').iterdir()], ['001.json'])
    def test_new_content_gets_next_sequence(self):
        self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 8)
        third = self._write(make_items(self.models, 'b', 2, '2026-06-10'), '2026-06-10', 9)
        self.assertEqual((third['sequence'], third['overwritten']), ('002', False))
    def test_fingerprint_ignores_fetched_at(self):
        self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 8)
        self.assertTrue(self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 20)['overwritten'])
    def test_latest_snapshot_on_or_before(self):
        self._write(make_items(self.models, 'a', 1, '2026-06-08'), '2026-06-08')
        self._write(make_items(self.models, 'b', 1, '2026-06-10'), '2026-06-10')
        found = self.db.latest_snapshot('bilibili', 'bilibili:1000001', '2026-06-09', self.root)
        self.assertEqual(found[0]['date'], '2026-06-08')
        self.assertIsNone(self.db.latest_snapshot('bilibili', 'bilibili:1000001', '2026-06-01', self.root))
    def test_history_keys_only_earlier_snapshots(self):
        self._write(make_items(self.models, 'a', 2, '2026-06-09'), '2026-06-09', 8)
        late = self._write(make_items(self.models, 'b', 2, '2026-06-10'), '2026-06-10', 8)
        ids, urls = self.db.history_keys('bilibili', 'bilibili:1000001', self._raw(late['path'])['fetched_at'], self.root)
        self.assertTrue({'a-0', 'a-1'} <= ids and 'b-0' not in ids)
        self.assertTrue('https://example.com/a/0' in urls and 'https://example.com/b/0' not in urls)
    def test_inventory_counts_only_latest_snapshot_per_subject(self):
        self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 8)
        self._write(make_items(self.models, 'b', 3, '2026-06-10'), '2026-06-10', 9)
        rows = self.db.inventory(base=self.root)
        self.assertEqual((len(rows), rows[0]['date'], rows[0]['items']), (1, '2026-06-10', 3))
    def test_prune_dry_run_then_apply(self):
        self._write(make_items(self.models, 'old', 1, '2020-01-01'), '2020-01-01')
        old = self.root / 'database' / 'up主' / '1000001' / '2020-01-01'
        self.assertIn('up主/1000001/2020-01-01', self.db.prune(30, self.root, dry_run=True)['removed'])
        self.assertTrue(old.is_dir())
        self.db.prune(30, self.root, dry_run=False)
        self.assertFalse(old.exists())
    def test_gc_covers_removes_unreferenced(self):
        rows = make_items(self.models, 'a', 1, '2026-06-10')
        rows[0].cover_file = 'covers/keep.jpg'
        self._write(rows, '2026-06-10')
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'keep.jpg').write_bytes(b'x')
        (covers / 'stale.jpg').write_bytes(b'y')
        self.assertEqual(self.db.gc_covers(self.root, dry_run=False), ['stale.jpg'])
        self.assertTrue((covers / 'keep.jpg').exists())
    def _prune_fail(self, target_suffix, call):
        orig = self.db.shutil.rmtree
        def fake(path, *a, **k):
            if str(path).replace('\\', '/').endswith(target_suffix):
                raise OSError('locked')
            return orig(path, *a, **k)
        self.db.shutil.rmtree = fake
        try:
            return call()
        finally:
            self.db.shutil.rmtree = orig
    def test_prune_reports_failure(self):
        self._write(make_items(self.models, 'old', 1, '2020-01-01'), '2020-01-01')
        old = self.root / 'database' / 'up主' / '1000001' / '2020-01-01'
        result = self._prune_fail('2020-01-01', lambda: self.db.prune(30, self.root, dry_run=False))
        self.assertNotIn('up主/1000001/2020-01-01', result['removed'])
        self.assertEqual(result['failed'][0]['path'], 'up主/1000001/2020-01-01')
        self.assertIn('locked', result['failed'][0]['error'])
        self.assertTrue(old.is_dir())
    def test_prune_results_removes_expired_issue_files_only(self):
        result_dir = self.root / 'result'
        result_dir.mkdir(parents=True, exist_ok=True)
        old = result_dir / '2020-01-01-第1期.html'
        fresh = result_dir / ('%s-第1期.html' % self.models.today_str())
        search = result_dir / '全库搜索.html'
        for path in (old, fresh, search):
            path.write_text('x', encoding='utf-8')
        preview = self.db.prune_results(30, self.root, dry_run=True)
        self.assertEqual(preview['removed'], [old.name])
        self.assertTrue(old.is_file())
        applied = self.db.prune_results(30, self.root, dry_run=False)
        self.assertEqual(applied['removed'], [old.name])
        self.assertFalse(old.exists())
        self.assertTrue(fresh.is_file() and search.is_file())
    def test_prune_results_reports_failure(self):
        target = self.root / 'result' / '2020-01-01-第1期.html'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('x', encoding='utf-8')
        original = Path.unlink
        def fake(self_path, *a, **k):
            if self_path.name == target.name:
                raise OSError('locked')
            return original(self_path, *a, **k)
        with mock.patch.object(Path, 'unlink', fake):
            result = self.db.prune_results(30, self.root, dry_run=False)
        self.assertNotIn(target.name, result['removed'])
        self.assertEqual(result['failed'][0]['path'], target.name)
        self.assertIn('locked', result['failed'][0]['error'])
        self.assertTrue(target.is_file())
    def test_gc_covers_reports_failure(self):
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'stale.jpg').write_bytes(b'x')
        failures = []
        with mock.patch.object(Path, 'unlink', side_effect=OSError('locked')):
            removed = self.db.gc_covers(self.root, dry_run=False, failures=failures)
        self.assertEqual(removed, ['stale.jpg'])
        self.assertTrue(failures and 'stale.jpg' in failures[0] and 'locked' in failures[0])
    def _count_reads(self, fn):
        orig = self.db._read_snapshot
        calls = {'n': 0}
        def counting(path):
            calls['n'] += 1
            return orig(path)
        self.db._read_snapshot = counting
        try:
            return fn(), calls
        finally:
            self.db._read_snapshot = orig
    def test_load_snapshot_cache_respects_mtime(self):
        path = self._write(make_items(self.models, 'a', 1, '2026-06-10'), '2026-06-10', 8)['path']
        cache = {}
        def run():
            first = self.db.load_snapshot(path, cache)
            second = self.db.load_snapshot(path, cache)
            payload = self._raw(path)
            payload['items'][0]['title'] = 'changed ' + 'x' * 60
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
            third = self.db.load_snapshot(path, cache)
            return first, second, third
        (first, second, third), calls = self._count_reads(run)
        self.assertIs(first, second)
        self.assertTrue(third['items'][0]['title'].startswith('changed'))
        self.assertEqual(calls['n'], 2)
    def test_referenced_covers_uses_cache(self):
        rows = make_items(self.models, 'c', 1, '2026-06-10')
        rows[0].cover_file = 'covers/keep.jpg'
        written = self._write(rows, '2026-06-10')
        cache = {}
        self.db.load_snapshot(written['path'], cache)
        used, calls = self._count_reads(lambda: self.db.referenced_covers(self.root, cache))
        self.assertIn('keep.jpg', used)
        self.assertEqual(calls['n'], 0)
    def test_prune_passes_cache_to_gc(self):
        today = self.models.today_str()
        rows = make_items(self.models, 'c', 1, today)
        rows[0].cover_file = 'covers/keep.jpg'
        written = self._write(rows, today)
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'keep.jpg').write_bytes(b'k')
        (covers / 'stale.jpg').write_bytes(b's')
        cache = {}
        self.db.load_snapshot(written['path'], cache)
        result, calls = self._count_reads(lambda: self.db.prune(30, self.root, dry_run=False, cache=cache))
        self.assertEqual((calls['n'], result['covers']), (0, ['stale.jpg']))
        self.assertTrue((covers / 'keep.jpg').exists() and not (covers / 'stale.jpg').exists())
    def test_scan_finds_all_three_sources(self):
        self._write(make_items(self.models, 'a', 1, '2026-06-10'), '2026-06-10')
        self.db.write_snapshot('douyin_hot', 'hot', '抖音热榜', make_items(self.models, 'h', 1, '2026-06-10'), support.at_local('2026-06-10'), self.root)
        self.db.write_snapshot('rss', 'rss:demo-12345678', '订阅', make_items(self.models, 'r', 1, '2026-06-10'), support.at_local('2026-06-10'), self.root)
        self.assertEqual({r['source'] for r in self.db.scan_snapshots(self.root)}, {'bilibili', 'douyin_hot', 'rss'})
        self.assertTrue((self.root / 'database' / '热榜' / '2026-06-10' / '001.json').is_file())
        self.assertTrue((self.root / 'database' / 'rss' / 'demo-12345678' / '2026-06-10' / '001.json').is_file())
    def test_avatar_file_persisted_and_gc_keeps_it(self):
        written = self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', make_items(self.models, 'a', 1, '2026-06-10'), support.at_local('2026-06-10', 8), self.root, avatar_file='covers/avatar.jpg')
        self.assertEqual(self._raw(written['path'])['avatar_file'], 'covers/avatar.jpg')
        covers = self.root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        (covers / 'avatar.jpg').write_bytes(b'a')
        (covers / 'stale.jpg').write_bytes(b's')
        self.assertIn('avatar.jpg', self.db.referenced_covers(self.root))
        self.assertEqual(self.db.gc_covers(self.root, dry_run=False), ['stale.jpg'])
        self.assertTrue((covers / 'avatar.jpg').exists())
    def test_avatar_file_omitted_when_empty_and_normalized(self):
        written = self._write(make_items(self.models, 'a', 1, '2026-06-10'), '2026-06-10', 8)
        self.assertNotIn('avatar_file', self._raw(written['path']))
        self.assertEqual(self.db.normalize_avatar_file('..\\some\\avatar.png'), 'covers/avatar.png')
        self.assertEqual(self.db.normalize_avatar_file(''), '')
    def test_same_content_avatar_failure_keeps_old(self):
        first = self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', make_items(self.models, 'a', 2, '2026-06-10'), support.at_local('2026-06-10', 8), self.root, avatar_file='covers/old.jpg')
        second = self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', make_items(self.models, 'a', 2, '2026-06-10'), support.at_local('2026-06-10', 9), self.root, avatar_file='')
        self.assertEqual((first['path'], second['path'], second['overwritten'], self._raw(second['path'])['avatar_file']), (second['path'], first['path'], True, 'covers/old.jpg'))
        third = self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', make_items(self.models, 'a', 2, '2026-06-10'), support.at_local('2026-06-10', 10), self.root, avatar_file='covers/new.jpg')
        self.assertEqual(self._raw(third['path'])['avatar_file'], 'covers/new.jpg')
    def test_same_content_overwrite_reads_previous_once(self):
        self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 8)
        orig = self.paths.read_json
        calls = {'n': 0}
        def counting(path, *a, **k):
            calls['n'] += 1
            return orig(path, *a, **k)
        self.paths.read_json = counting
        try:
            again = self._write(make_items(self.models, 'a', 2, '2026-06-10'), '2026-06-10', 9)
        finally:
            self.paths.read_json = orig
        self.assertEqual((again['overwritten'], calls['n']), (True, 1))
    def test_history_keys_reads_raw_items_without_constructing_item(self):
        old = self._write(make_items(self.models, 'a', 2, '2026-06-09'), '2026-06-09', 8)
        raw = self._raw(old['path'])
        raw['items'] += [{'id': 'bad-url', 'title': '坏链接', 'url': 'javascript:alert(1)'}, {'id': 'track', 'title': '跟踪', 'url': 'https://example.com/p?utm_source=x&b=2'}]
        old['path'].write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
        late = self._write(make_items(self.models, 'b', 2, '2026-06-10'), '2026-06-10', 8)
        stamp = self._raw(late['path'])['fetched_at']
        orig = self.models.Item.from_dict
        self.models.Item.from_dict = lambda p: (_ for _ in ()).throw(AssertionError('不应构造 Item'))
        try:
            ids, urls = self.db.history_keys('bilibili', 'bilibili:1000001', stamp, self.root)
        finally:
            self.models.Item.from_dict = orig
        self.assertTrue({'a-0', 'a-1', 'bad-url', 'track'} <= ids and 'b-0' not in ids)
        self.assertTrue({'https://example.com/a/0', 'https://example.com/p?b=2'} <= urls and all(u.startswith('https://') for u in urls))
if __name__ == '__main__':
    unittest.main()
