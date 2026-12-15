from __future__ import annotations
import hashlib
import os
import re
import unittest
from pathlib import Path
import support
GOLDEN_SHA256 = "6237cc60ee6ba7f1afe2b1deac8049e79fcdb121491eeb35f66e1a4419551a61"
GOLDEN_DATA = "78be970908be7f6f074051b16fbb753250684693fd8c89cf73c8f66755b2edc0"
DATA_RE = re.compile(r'<script id="dailybrief-data" type="application/json">(.*?)</script>', re.S)
def _replace_golden_constants(source: str, html_hash: str, data_hash: str) -> str:
    updated, html_count = re.subn('^GOLDEN_SHA256 = "[0-9a-f]{64}"$', 'GOLDEN_SHA256 = "%s"' % html_hash, source, count=1, flags=re.MULTILINE)
    updated, data_count = re.subn('^GOLDEN_DATA = "[0-9a-f]{64}"$', 'GOLDEN_DATA = "%s"' % data_hash, updated, count=1, flags=re.MULTILINE)
    if html_count != 1 or data_count != 1:
        raise RuntimeError('golden 常量定位失败：GOLDEN_SHA256=%d GOLDEN_DATA=%d' % (html_count, data_count))
    return updated
class GoldenTest(support.SkillTest):
    def _seed(self):
        rss = [person for person in self.config_mod.load_config(self.root)['people'] if person['platform'] == 'rss'][0]
        rss_identity = self.config_mod.person_identity_of(rss)
        def item(id_, source, date_str, hour, owner=''):
            return support.make_item(self.models, id_, source, date_str, hour, owner=owner)
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item('a-0', 'bilibili', '2026-06-09', 12), item('a-1', 'bilibili', '2026-06-09', 13)], support.at_local('2026-06-09', 8), self.root)
        self.db.write_snapshot('rss', rss_identity, '示例订阅', [item('r-0', 'rss', '2026-06-09', 10, owner=rss_identity)], support.at_local('2026-06-09', 8), self.root)
        self.db.write_snapshot('bilibili', 'bilibili:1000001', '示例UP主', [item('a-0', 'bilibili', '2026-06-09', 12), item('a-1', 'bilibili', '2026-06-09', 13), item('c-0', 'bilibili', '2026-06-10', 14)], support.at_local('2026-06-10', 8), self.root)
        self.db.write_snapshot('bilibili', 'bilibili:1000002', '生活博主', [item('b-0', 'bilibili', '2026-06-10', 9, owner='1000002'), item('b-1', 'bilibili', '2026-06-10', 11, owner='1000002')], support.at_local('2026-06-10', 8), self.root)
        self.db.write_snapshot('rss', rss_identity, '示例订阅', [item('r-0', 'rss', '2026-06-09', 10, owner=rss_identity), item('r-1', 'rss', '2026-06-10', 16, owner=rss_identity)], support.at_local('2026-06-10', 8), self.root)
        self.db.write_snapshot('douyin_hot', 'hot', '抖音热榜', [item('h-0', 'douyin_hot', '2026-06-10', 10), item('h-1', 'douyin_hot', '2026-06-10', 10), item('h-2', 'douyin_hot', '2026-06-10', 10)], support.at_local('2026-06-10', 9), self.root)
    def _build_artifacts(self):
        support.write_config(self.root, people=[{'platform': 'bilibili', 'name': '示例UP主', 'uid': '1000001', 'enabled': True}, {'platform': 'bilibili', 'name': '生活博主', 'uid': '1000002', 'enabled': True}, {'platform': 'rss', 'name': '示例订阅', 'url': 'https://example.com/feed', 'enabled': True}], zones=[{'name': '科技', 'members': ['bilibili:1000001', 'bilibili:1000002']}, {'name': '生活', 'members': ['bilibili:1000002']}])
        config = self.config_mod.load_config(self.root)
        self._seed()
        page = self.render.build_page(config, '2026-06-10', self.root)
        raw = Path(page['file']).read_bytes()
        assert raw.startswith(b'\xef\xbb\xbf')
        html = raw.decode('utf-8-sig')
        version = (self.root / 'VERSION').read_text(encoding='utf-8').strip()
        match = DATA_RE.search(html)
        assert match, '缺少内联数据块'
        return (html.replace(version, '<VERSION>'), match.group(1))
    def _build_html(self) -> str:
        return self._build_artifacts()[0]
    def test_issue_html_is_byte_stable(self):
        html, data = self._build_artifacts()
        digest = hashlib.sha256(html.encode('utf-8')).hexdigest()
        data_digest = hashlib.sha256(data.encode('utf-8')).hexdigest()
        if os.environ.get('DAILYBRIEF_UPDATE_GOLDEN') == '1':
            path = Path(__file__).resolve()
            updated = _replace_golden_constants(path.read_text(encoding='utf-8'), digest, data_digest)
            with path.open('w', encoding='utf-8', newline='\n') as handle:
                handle.write(updated)
            print('GOLDEN_SHA256 = %s' % digest)
            print('GOLDEN_DATA = %s' % data_digest)
            return
        self.assertEqual(digest, GOLDEN_SHA256)
        self.assertEqual(data_digest, GOLDEN_DATA)
    def test_two_builds_are_identical(self):
        first = self._build_artifacts()
        second = self._build_artifacts()
        self.assertEqual(first, second)
    def test_replace_golden_constants_helper(self):
        sample = 'GOLDEN_SHA256 = "%s"\nGOLDEN_DATA = "%s"\n' % ('0' * 64, '1' * 64)
        updated = _replace_golden_constants(sample, 'a' * 64, 'b' * 64)
        self.assertIn('GOLDEN_SHA256 = "%s"' % ('a' * 64), updated)
        self.assertIn('GOLDEN_DATA = "%s"' % ('b' * 64), updated)
        with self.assertRaises(RuntimeError):
            _replace_golden_constants('no constants here', 'a' * 64, 'b' * 64)
if __name__ == '__main__':
    unittest.main()
