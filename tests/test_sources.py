from __future__ import annotations
import unittest
import support
class SourcesTest(support.SkillTest):
    def setUp(self):
        super().setUp()
        from sources import bilibili, douyin_hot, rss
        self.bilibili, self.douyin, self.rss = bilibili, douyin_hot, rss
    def test_douyin_parses_hot_words(self):
        payload = support.fixture_json('douyin_hot.ok.json')
        self.assertTrue(self.douyin.valid(payload))
        items = self.douyin.parse(payload)
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0].source, 'douyin_hot')
        self.assertEqual(items[0].title, '热榜第一词')
        self.assertTrue(items[0].url.startswith('https://www.douyin.com/search/'))
        self.assertTrue(items[0].published_at)
    def test_douyin_rejects_error_payload(self):
        self.assertFalse(self.douyin.valid(support.fixture_json('douyin_hot.fail.json')))
    def test_bilibili_parses_videos(self):
        payload = support.fixture_json('bilibili.ok.json')
        self.assertTrue(self.bilibili.valid(payload))
        items = self.bilibili.parse(payload, '1000001', '示例UP主')
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].owner_id, '1000001')
        self.assertEqual(items[0].url, 'https://www.bilibili.com/video/BV1aa411c7d1')
        self.assertEqual(items[0].author, '示例UP主')
        self.assertTrue(items[0].cover.startswith('http'))
    def test_bilibili_rejects_error_payload(self):
        self.assertFalse(self.bilibili.valid(support.fixture_json('bilibili.fail.json')))
    def test_bilibili_request_shape(self):
        self.assertIn('mid=1000001', self.bilibili.build_url('1000001'))
        self.assertIn('ps=10', self.bilibili.build_url('1000001'))
        headers = self.bilibili.headers('1000001')
        self.assertIn('m.bilibili.com', headers['Referer'])
        self.assertTrue(headers['User-Agent'].startswith('Mozilla/5.0'))
    def test_bilibili_bvid_fallback_goes_through_safe_url(self):
        models = self.mods['models']
        good = models.normalize_item({'title': '正常', 'bvid': 'BV1ok'}, 'bilibili')
        self.assertEqual(good.url, 'https://www.bilibili.com/video/BV1ok')
        bad = models.normalize_item({'title': '坏', 'bvid': 'BV1\x00bad'}, 'bilibili')
        self.assertEqual(bad.url, '')
    def test_invisible_bidi_and_zero_width_chars_are_stripped(self):
        models = self.mods['models']
        self.assertEqual(models.clean_text('标题\u202e翻转\u200b文本\ufeff'), '标题翻转文本')
        item = models.normalize_item({'title': '标题\u202e反转', 'link': 'https://example.com/x'}, 'rss')
        self.assertEqual(item.title, '标题反转')
    def test_bilibili_cover_headers(self):
        for url in ('https://i0.hdslb.com/bfs/archive/a.jpg', 'https://hdslb.com/a.jpg'):
            headers = self.bilibili.cover_headers(url)
            self.assertIn('image/', headers['Accept'])
            self.assertEqual(headers['Referer'], 'https://www.bilibili.com/')
        other = self.bilibili.cover_headers('https://example.com/a.jpg')
        self.assertIn('image/', other['Accept'])
        self.assertNotIn('Referer', other)
    def test_rss_parses_feed(self):
        text = support.fixture('rss.ok.xml')
        self.assertTrue(self.rss.validate_feed(text))
        items = self.rss.parse(text, base_url='https://example.com/feed', owner_id='rss:demo-12345678', name='示例订阅')
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].title, '订阅文章一：标题')
        self.assertEqual(items[0].author, '示例订阅')
        self.assertEqual(items[0].owner_id, 'rss:demo-12345678')
        self.assertEqual(items[0].cover, 'https://example.com/img/one.png')
        self.assertTrue(items[0].summary.startswith('第一篇文章的摘要'))
    def test_rss_rejects_dtd(self):
        self.assertFalse(self.rss.validate_feed(support.fixture('rss.fail.xml')))
    def _long_comment_prefix(self) -> str:
        return '<!--' + 'x' * 9000 + '-->'
    def test_rss_rejects_doctype_after_long_comment(self):
        payload = self._long_comment_prefix() + '<!DOCTYPE rss [<!ENTITY lol "pwned">]>' + '<rss><channel><item><title>&lol;</title></item></channel></rss>'
        self.assertFalse(self.rss.validate_feed(payload))
    def test_rss_rejects_entity_after_long_comment(self):
        payload = self._long_comment_prefix() + '<!ENTITY x "y">' + '<rss><channel><item><title>x</title></item></channel></rss>'
        self.assertFalse(self.rss.validate_feed(payload))
        self.assertFalse(self.rss.validate_feed(self._long_comment_prefix() + '<!  doctype rss><rss/>'))
    def test_rss_missing_pubdate_is_not_invented(self):
        text = '<rss version="2.0"><channel><item><title>无日期条目</title><link>https://example.com/no-date</link><guid>no-date</guid></item><item><title>有日期条目</title><link>https://example.com/dated</link><guid>dated</guid><pubDate>Wed, 10 Jun 2026 12:00:00 +0800</pubDate></item></channel></rss>'
        items = self.rss.parse(text, base_url='https://example.com/feed', owner_id='rss:demo-12345678', name='示例订阅')
        by_title = {entry.title: entry for entry in items}
        self.assertEqual(set(by_title), {'无日期条目', '有日期条目'})
        self.assertEqual(by_title['无日期条目'].published_at, '')
        self.assertTrue(by_title['有日期条目'].published_at)
    def test_rss_guid_becomes_native_id(self):
        text = support.fixture('rss.ok.xml')
        items = self.rss.parse(text, base_url='https://example.com/feed', owner_id='rss:x', name='n')
        self.assertEqual(items[0].native_id, 'https://example.com/blog/post-1')
    def test_bilibili_avatar_helpers(self):
        url = self.bilibili.build_avatar_url('1000001')
        self.assertIn('acc/info', url)
        self.assertIn('mid=1000001', url)
        profile = {'code': 0, 'data': {'face': 'http://i0.hdslb.com/bfs/face/a.jpg'}}
        self.assertEqual(self.bilibili.avatar_url(profile), 'https://i0.hdslb.com/bfs/face/a.jpg')
        card = {'code': 0, 'data': {'card': {'face': '//i1.hdslb.com/bfs/face/b.png'}}}
        self.assertEqual(self.bilibili.avatar_url(card), 'https://i1.hdslb.com/bfs/face/b.png')
        videos = {'code': 0, 'data': {'list': {'vlist': [{'owner': {'face': 'https://i2.hdslb.com/bfs/face/c.webp'}}]}}}
        self.assertEqual(self.bilibili.avatar_url(videos), 'https://i2.hdslb.com/bfs/face/c.webp')
        for bad in ('javascript:alert(1)', 'data:image/png;base64,AAAA', 'https://u:p@i0.hdslb.com/a.jpg', 'https://i0.hdslb.com/a\x00b.jpg', ''):
            self.assertEqual(self.bilibili.avatar_url({'code': 0, 'data': {'face': bad}}), '', bad)
        self.assertEqual(self.bilibili.avatar_url({'code': 0, 'data': {}}), '')
        self.assertEqual(self.bilibili.avatar_url('bad'), '')
    def test_https_url_upgrades_and_rejects(self):
        models = self.mods['models']
        self.assertEqual(models.https_url('//example.com/a.jpg'), 'https://example.com/a.jpg')
        self.assertEqual(models.https_url('http://example.com/a.jpg'), 'https://example.com/a.jpg')
        self.assertEqual(models.https_url('HTTPS://example.com/a.jpg'), 'HTTPS://example.com/a.jpg')
        for bad in ('javascript:alert(1)', 'ftp://example.com/a', 'https://user:pw@example.com/a', 'https://example.com/\x00', ''):
            self.assertEqual(models.https_url(bad), '', bad)
    def test_rss_feed_avatar_sources_and_fallbacks(self):
        rss_text = '<rss version="2.0"><channel><title>t</title><image><url>http://example.com/logo.png</url><title>logo</title></image><item><title>a</title><description><![CDATA[<img src="https://example.com/item.png">]]></description></item></channel></rss>'
        self.assertEqual(self.rss.feed_avatar(rss_text, 'https://example.com/feed'), 'https://example.com/logo.png')
        atom_icon = '<feed xmlns="http://www.w3.org/2005/Atom"><title>t</title><icon>/static/icon.png</icon><entry><title>a</title></entry></feed>'
        self.assertEqual(self.rss.feed_avatar(atom_icon, 'https://example.com/atom.xml'), 'https://example.com/static/icon.png')
        atom_logo = '<feed xmlns="http://www.w3.org/2005/Atom"><title>t</title><logo>https://cdn.example.com/logo.jpg</logo></feed>'
        self.assertEqual(self.rss.feed_avatar(atom_logo, 'https://example.com/atom.xml'), 'https://cdn.example.com/logo.jpg')
        self.assertEqual(self.rss.feed_avatar('<rss><channel><item><title>x</title></item></channel></rss>', 'https://example.com/feed'), '')
        self.assertEqual(self.rss.feed_avatar('not xml', 'https://example.com/feed'), '')
        self.assertEqual(self.rss.feed_avatar(support.fixture('rss.ok.xml'), 'https://example.com/feed'), '')
        self.assertEqual(self.rss.feed_avatar(rss_text.replace('http://example.com/logo.png', 'javascript:alert(1)'), 'https://example.com/feed'), '')
        self.assertEqual(self.rss.feed_avatar(rss_text.replace('http://example.com/logo.png', 'https://u:p@example.com/logo.png'), 'https://example.com/feed'), '')
if __name__ == '__main__':
    unittest.main()
