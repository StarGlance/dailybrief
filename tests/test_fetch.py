import json
import unittest
import support
class FakeImage:
    body = b'\xff\xd8\xff' + b'0' * 64
    mime = 'image/jpeg'
class FetchTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        self.stamp = support.today_at(8, 0)
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'rss', 'name': '示例订阅', 'url': 'https://example.com/feed', 'enabled': True}])
        self._real_image = support.original('_download_image')
        self.fetch._download_image = lambda *a: ('', '')
    def _snap(self, rel):
        return json.loads((self.root / 'database' / rel).read_text(encoding='utf-8'))
    def _up_snap(self):
        return self._snap('up主/1000001/%s/001.json' % self.stamp[:10])
    def _stub_ok(self):
        self.fetch.get_json = lambda url, headers, validator, budget: support.fixture_json('bilibili.ok.json') if 'bilibili' in url else support.fixture_json('douyin_hot.ok.json')
        self.fetch.get_text = lambda *a: support.fixture('rss.ok.xml')
    def _avatar_json(self, face='https://i0.hdslb.com/bfs/face/a.jpg'):
        def fake(url, headers, validator, budget):
            if 'acc/info' in url:
                return {'code': 0, 'data': {'face': face}}
            return support.fixture_json('bilibili.ok.json') if 'bilibili' in url else support.fixture_json('douyin_hot.ok.json')
        self.fetch.get_json = fake
        self.fetch.get_text = lambda *a: support.fixture('rss.ok.xml')
    def test_success_writes_snapshots_and_state(self):
        self._stub_ok()
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertTrue(result['ok'])
        self.assertEqual((result['written'], result['overwritten']), (3, 0))
        state = self._snap('_state.json')
        self.assertEqual(state['last_fetch_at'], self.stamp)
        self.assertEqual(len(state['subjects']), 3)
        self.assertTrue(all('error' in row for row in state['subjects']))
    def test_failure_writes_nothing_for_that_subject(self):
        self.fetch.get_json = lambda url, *a: (_ for _ in ()).throw(self.fetch.HttpStatusError(403)) if 'bilibili' in url else support.fixture_json('douyin_hot.ok.json')
        self.fetch.get_text = lambda *a: support.fixture('rss.ok.xml')
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertEqual(result['written'], 2)
        self.assertTrue(any('403' in m for m in result['errors']))
        self.assertFalse((self.root / 'database' / 'up主' / '1000001').exists())
        self.assertTrue((self.root / 'database' / '热榜').exists())
    def test_dry_run_makes_no_requests(self):
        called = []
        self.fetch.get_json = lambda *a, **k: called.append('json')
        self.fetch.get_text = lambda *a, **k: called.append('text')
        result = self.fetch.run_fetch(self.root, dry_run=True)
        self.assertEqual((result['dry_run'], len(result['targets']), called), (True, 3, []))
        self.assertFalse((self.root / 'database' / '热榜').exists())
    def test_cover_is_content_addressed(self):
        self._stub_ok()
        self.fetch._download_image = self._real_image
        self.fetch.get = lambda url, **kwargs: FakeImage()
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertTrue(list((self.root / 'database' / 'covers').glob('*.jpg')), result.get('covers'))
        self.assertTrue(any(i['cover_file'].startswith('covers/') for i in self._up_snap()['items']))
    def test_broken_image_is_skipped_not_fatal(self):
        self._stub_ok()
        class Bad:
            body = b'<html>nope</html>'
            mime = 'text/html'
        self.fetch._download_image = self._real_image
        self.fetch.get = lambda url, **kwargs: Bad()
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertEqual(result['written'], 3)
        self.assertTrue(all(i['cover_file'] == '' for i in self._up_snap()['items']))
        self.assertGreater(result['covers']['failed'], 0)
    def test_retention_runs_after_fetch(self):
        self._stub_ok()
        old = [self.models.Item(id='old', source='bilibili', title='旧条目', published_at=support.at_local('2020-01-01'), owner_id='1000001')]
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', old, support.at_local('2020-01-01'), self.root)
        old_dir = self.root / 'database' / 'up主' / '1000001' / '2020-01-01'
        self.assertTrue(old_dir.is_dir())
        self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertFalse(old_dir.exists())
    def _thirty_one(self):
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': 'UP%d' % i, 'uid': str(2000000 + i), 'enabled': True} for i in range(31)])
    def test_too_many_people_is_reported(self):
        self._thirty_one()
        self._stub_ok()
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertEqual(result['written'], 31)
        self.assertTrue(any('超过单次上限' in m for m in result['errors']))
        self.assertFalse((self.root / 'database' / 'up主' / '2000030').exists())
        self.assertEqual(self._snap('_state.json')['people_cursor'], 30)
    def test_follow_rotation_covers_all(self):
        self._thirty_one()
        self._stub_ok()
        first = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertEqual((first['written'], self._snap('_state.json')['people_cursor']), (31, 30))
        second = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertTrue(second['ok'])
        self.assertEqual(self._snap('_state.json')['people_cursor'], 29)
        up = self.root / 'database' / 'up主'
        self.assertTrue((up / '2000030').is_dir())
        self.assertEqual(len([c for c in up.iterdir() if c.is_dir()]), 31)
        self.assertTrue(any('超过单次上限' in m for m in second['errors']))
    def test_dry_run_reflects_rotation(self):
        self._thirty_one()
        result = self.fetch.run_fetch(self.root, dry_run=True)
        self.assertEqual((len(result['targets']), result['targets'][0]['key'], result['people'], result['cursor']['next']), (31, 'hot', 30, 30))
        self.assertFalse((self.root / 'database' / '_state.json').exists())
    def test_over_limit_message_visible_in_text(self):
        self._thirty_one()
        self._stub_ok()
        text = self.cli_text._fetch_text(self.fetch.run_fetch(self.root, now=self.stamp))
        self.assertIn('超过单次上限', text)
        self.assertIn('下次从第 31 位继续', text)
        self.assertIn('注意：全局错误X', self.cli_text._fetch_text({'subjects': [], 'errors': ['全局错误X'], 'written': 0}))
    def test_fetch_error_is_not_retried(self):
        calls = {'n': 0}
        def broken():
            calls['n'] += 1
            raise self.fetch.FetchError('响应不是合法 JSON')
        with self.assertRaises(self.fetch.FetchError):
            self.fetch.with_retry(broken, self.fetch.Budget(5), attempts=3, base=0.01)
        self.assertEqual(calls['n'], 1)
    def test_invalid_json_is_not_retried(self):
        calls = {'n': 0}
        class Bad:
            headers = {}
            text = '<html>nope</html>'
        def fake(*a, **k):
            calls['n'] += 1
            return Bad()
        self.fetch.get = fake
        with self.assertRaises(self.fetch.FetchError):
            self.fetch.get_json('https://example.com/data.json', None, lambda d: True, self.fetch.Budget(5))
        self.assertEqual(calls['n'], 1)
    def test_retry_policy_does_not_retry_304(self):
        calls = {'n': 0}
        def f():
            calls['n'] += 1
            raise self.fetch.HttpStatusError(304)
        with self.assertRaises(self.fetch.HttpStatusError):
            self.fetch.with_retry(f, self.fetch.Budget(5), attempts=3, base=0.01)
        self.assertEqual(calls['n'], 1)
    def test_error_message_not_truncated(self):
        msg = '错' * 250
        def fake(url, *a):
            if 'bilibili' in url:
                raise self.fetch.FetchError(msg)
            return support.fixture_json('douyin_hot.ok.json')
        self.fetch.get_json = fake
        self.fetch.get_text = lambda *a: support.fixture('rss.ok.xml')
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        row = [e for e in result['subjects'] if e['source'] == 'bilibili'][0]
        self.assertEqual(row['error'], msg)
        self.assertTrue(any(msg in m for m in result['errors']))
    def test_fetch_subjects_filters_targets(self):
        self.db.write_state({'schema_version': 1, 'people_cursor': 7, 'subjects': []}, self.root)
        self._stub_ok()
        result = self.fetch.run_fetch(self.root, now=self.stamp, subjects=['bilibili:1000001'])
        self.assertEqual((result['written'], [r['source'] for r in result['subjects']]), (1, ['bilibili']))
        self.assertTrue((self.root / 'database' / 'up主' / '1000001' / self.stamp[:10] / '001.json').is_file())
        self.assertEqual(list((self.root / 'database' / '热榜').glob('*')), [])
        self.assertFalse((self.root / 'database' / 'rss').exists() and list((self.root / 'database' / 'rss').iterdir()))
        self.assertEqual(self._snap('_state.json')['people_cursor'], 7)
    def test_retry_policy_retries_429_and_5xx(self):
        calls = {'n': 0}
        def flaky():
            calls['n'] += 1
            if calls['n'] == 1:
                raise self.fetch.HttpStatusError(429, {'retry-after': '0'})
            if calls['n'] == 2:
                raise self.fetch.HttpStatusError(503)
            return 'ok'
        self.assertEqual(self.fetch.with_retry(flaky, self.fetch.Budget(5), attempts=3, base=0.01), 'ok')
        self.assertEqual(calls['n'], 3)
    def test_retry_policy_does_not_retry_403(self):
        calls = {'n': 0}
        def denied():
            calls['n'] += 1
            raise self.fetch.HttpStatusError(403)
        with self.assertRaises(self.fetch.HttpStatusError):
            self.fetch.with_retry(denied, self.fetch.Budget(5), attempts=3, base=0.01)
        self.assertEqual(calls['n'], 1)
    def test_hot_only_when_no_people(self):
        support.write_config(self.root, people=[])
        self._stub_ok()
        self.assertEqual(self.fetch.run_fetch(self.root, now=self.stamp)['written'], 1)
        self.assertTrue((self.root / 'database' / '热榜' / self.stamp[:10] / '001.json').is_file())
    def test_avatar_download_and_snapshot(self):
        self._avatar_json()
        self.fetch._download_image = support.original('_download_image')
        self.fetch.get = lambda url, **kwargs: FakeImage()
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertTrue(result['ok'])
        self.assertEqual((result['avatars']['requested'], result['avatars']['loaded'], result['avatars']['failed'], result['avatars']['mapped'], result['errors']), (1, 1, 0, 1, []))
        snap = self._up_snap()
        self.assertTrue(snap['avatar_file'].startswith('covers/') and snap['avatar_file'].endswith('.jpg'))
        self.assertTrue((self.root / 'database' / 'covers' / snap['avatar_file'].split('/', 1)[1]).is_file())
    def test_avatar_request_failure_does_not_break_fetch(self):
        def fake(url, *a):
            if 'acc/info' in url:
                raise self.fetch.HttpStatusError(412)
            return support.fixture_json('bilibili.ok.json') if 'bilibili' in url else support.fixture_json('douyin_hot.ok.json')
        self.fetch.get_json = fake
        self.fetch.get_text = lambda *a: support.fixture('rss.ok.xml')
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertTrue(result['ok'])
        self.assertEqual((result['written'], result['avatars']['requested']), (3, 0))
        self.assertFalse(any('头像' in m for m in result['errors']))
        snap = self._up_snap()
        self.assertNotIn('avatar_file', snap)
        self.assertEqual(len(snap['items']), 3)
    def test_avatar_download_failure_keeps_old_same_content(self):
        self._avatar_json()
        self.fetch._download_image = lambda *a: ('covers/old.jpg', '')
        self.assertEqual(self.fetch.run_fetch(self.root, now=self.stamp)['avatars']['loaded'], 1)
        self.fetch._download_image = lambda *a: ('', 'boom')
        second = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertTrue(second['ok'])
        self.assertEqual((second['avatars']['failed'], second['errors']), (1, []))
        self.assertGreaterEqual(second['overwritten'], 2)
        self.assertEqual(self._up_snap()['avatar_file'], 'covers/old.jpg')
    def test_broken_avatar_is_skipped_not_fatal(self):
        self._avatar_json()
        self.fetch._download_image = support.original('_download_image')
        class Bad:
            body = b'<html>nope</html>'
            mime = 'text/html'
        self.fetch.get = lambda url, **kwargs: Bad()
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertEqual((result['ok'], result['written'], result['avatars']['failed'], result['errors']), (True, 3, 1, []))
    def test_shared_download_paths_keep_limits_and_batch_stats(self):
        seen = []
        def fake_get(url, **kwargs):
            seen.append((url, kwargs.get('max_bytes')))
            return FakeImage()
        self.fetch.get = fake_get
        try:
            cover = support.original('_download_image')('http://i0.hdslb.com/a.jpg', self.root, self.fetch.Budget(5), self.limits.COVER_MAX_BYTES, 'cover')
            avatar = support.original('_download_image')('//i0.hdslb.com/avatar.jpg', self.root, self.fetch.Budget(5), self.limits.AVATAR_MAX_BYTES, 'avatar')
        finally:
            support.restore_fetch(self.fetch)
        self.assertTrue(cover[0].startswith('covers/') and not cover[1])
        self.assertEqual(avatar, cover)
        self.assertEqual([s[0] for s in seen], ['https://i0.hdslb.com/a.jpg@480w_270h_1e_1c.jpg', 'https://i0.hdslb.com/avatar.jpg@96w_96h_1e_1c.jpg'])
        self.assertEqual([s[1] for s in seen], [self.limits.COVER_MAX_BYTES, self.limits.AVATAR_MAX_BYTES])
        calls = []
        def fake_batch(tasks, folder, base):
            calls.append(tasks)
            return ({url: 'covers/shared.jpg' for url, _kind in tasks}, {'avatar': {'cached': 0, 'loaded': 1, 'failed': 0}, 'cover': {'cached': 0, 'loaded': 1, 'failed': 0}})
        real_batch = self.fetch._download_batch
        try:
            self.fetch._download_batch = fake_batch
            item = support.make_item(self.models, 'shared-1', 'bilibili', '2026-06-10')
            item.cover = 'https://example.com/c.jpg'
            fetched = [{'error': '', 'items': [object()], 'avatar': 'https://example.com/a.jpg'}]
            stats = self.fetch.download_media(fetched, [item], self.root)
        finally:
            self.fetch._download_batch = real_batch
        self.assertEqual(calls, [[('https://example.com/a.jpg', 'avatar'), ('https://example.com/c.jpg', 'cover')]])
        self.assertEqual((stats['covers']['requested'], stats['covers']['loaded'], stats['covers']['failed'], stats['covers']['mapped'], item.cover_file), (1, 1, 0, 1, 'covers/shared.jpg'))
        self.assertEqual((stats['avatars']['requested'], stats['avatars']['loaded'], stats['avatars']['failed'], stats['avatars']['mapped'], fetched[0]['avatar_file']), (1, 1, 0, 1, 'covers/shared.jpg'))
    def test_url_cache_skips_second_download(self):
        self.fetch._download_image = support.original('_download_image')
        item = support.make_item(self.models, 'cache-1', 'bilibili', '2026-06-10')
        item.cover = 'https://i0.hdslb.com/bfs/archive/cache.jpg'
        self.fetch.get = lambda url, **kwargs: FakeImage()
        first = self.fetch.download_media([], [item], self.root)
        self.assertEqual((first['covers']['loaded'], first['covers']['cached']), (1, 0))
        item2 = support.make_item(self.models, 'cache-2', 'bilibili', '2026-06-10')
        item2.cover = 'https://i0.hdslb.com/bfs/archive/cache.jpg'
        second = self.fetch.download_media([], [item2], self.root)
        self.assertEqual((second['covers']['loaded'], second['covers']['cached'], second['covers']['mapped']), (0, 1, 1))
        self.assertEqual(item.cover_file, item2.cover_file)
    def test_content_type_spoofed_html_is_rejected_by_magic_check(self):
        class Spoof:
            body = b'<html>definitely not an image</html>'
            mime = 'image/jpeg'
        self.fetch._download_image = self._real_image
        self.fetch.get = lambda url, **kwargs: Spoof()
        folder = self.root / 'database' / 'covers'
        folder.mkdir(parents=True, exist_ok=True)
        result = self.fetch._download_image('https://example.com/evil.jpg', folder, self.fetch.Budget(5), 1024 * 1024, 'cover')
        self.assertEqual(result[0], '')
        self.assertIn('魔数', result[1])
        self.assertEqual(list(folder.glob('*.jpg')), [])
    def test_magic_number_is_authoritative_for_extension(self):
        class PngLabeledJpeg:
            body = b'\x89PNG\r\n\x1a\n' + b'0' * 32
            mime = 'image/jpeg'
        self.fetch._download_image = self._real_image
        self.fetch.get = lambda url, **kwargs: PngLabeledJpeg()
        folder = self.root / 'database' / 'covers'
        folder.mkdir(parents=True, exist_ok=True)
        result = self.fetch._download_image('https://example.com/pic.jpg', folder, self.fetch.Budget(5), 1024 * 1024, 'cover')
        self.assertTrue(result[0].startswith('covers/'))
        self.assertTrue(result[0].endswith('.png'))
        self.assertTrue((self.root / 'database' / result[0]).is_file())
    def test_spoofed_image_does_not_block_fetch_or_count_as_loaded(self):
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}])
        self._stub_ok()
        class Spoof:
            body = b'<html>not an image</html>'
            mime = 'image/jpeg'
        self.fetch._download_image = self._real_image
        self.fetch.get = lambda url, **kwargs: Spoof()
        result = self.fetch.run_fetch(self.root, now=self.stamp)
        self.assertTrue(result['ok'])
        self.assertEqual(result['covers']['loaded'], 0)
        self.assertGreater(result['covers']['failed'], 0)
        self.assertEqual(list((self.root / 'database' / 'covers').glob('*.jpg')), [])

if __name__ == '__main__':
    unittest.main()
