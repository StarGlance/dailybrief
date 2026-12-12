from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from images import _image_url  # noqa: E402
from models import Item, Section, ViewModel, stable_id  # noqa: E402
from render import render_html  # noqa: E402
from sources.rss import parse_feed  # noqa: E402


class ImageTests(unittest.TestCase):
    def test_bilibili_thumbnail_and_protocol_relative(self):
        self.assertEqual(
            _image_url("http://i0.hdslb.com/bfs/archive/a.jpg", 640),
            "https://i0.hdslb.com/bfs/archive/a.jpg@640w_360h_1c.jpg",
        )
        self.assertEqual(
            _image_url("//i0.hdslb.com/bfs/archive/a.jpg@100w.jpg", 480),
            "https://i0.hdslb.com/bfs/archive/a.jpg@480w_270h_1c.jpg",
        )
        self.assertEqual(_image_url("https://example.com/a.jpg", 640), "https://example.com/a.jpg")
        self.assertEqual(_image_url("javascript:alert(1)", 640), "")

    def test_rss_finds_item_image_but_not_feed_logo(self):
        xml = """<?xml version="1.0"?>
        <rss xmlns:media="http://search.yahoo.com/mrss/">
          <channel><title>T</title>
            <image><url>https://example.com/logo.png</url></image>
            <item><title>A</title><link>/a</link>
              <description><![CDATA[<p>x</p><img src="/a.jpg">]]></description>
            </item>
            <item><title>B</title><link>https://example.com/b</link>
              <media:thumbnail url="https://cdn.example.com/b.jpg"/>
            </item>
          </channel>
        </rss>"""
        rows = parse_feed(xml, "https://example.com/feed.xml")
        self.assertEqual(rows[0]["link"], "https://example.com/a")
        self.assertEqual(rows[0]["cover"], "https://example.com/a.jpg")
        self.assertEqual(rows[1]["cover"], "https://cdn.example.com/b.jpg")

    def test_render_uses_data_uri_only(self):
        item = Item(
            id=stable_id("bilibili", "BV1", "https://example.com/v", "标题"),
            source="bilibili",
            title="标题",
            url="https://example.com/v",
            author="作者",
            published_at="2026-12-02T08:00:00+08:00",
            summary="摘要",
            cover="http://i0.hdslb.com/a.jpg",
            zone="关注",
            fetched_at="2026-12-02T08:00:00+08:00",
        )
        item.cover_data = "data:image/jpeg;base64," + base64.b64encode(b"x").decode("ascii")
        view = ViewModel(
            title="测试",
            subtitle="",
            date="2026-12-02",
            notice="",
            meta={"layout": "standard"},
            sections=[Section("z", "关注", [item], "")],
            footer="",
        )
        html = render_html(view, {"appearance": {"theme": "dark", "accent": "#5aa9ff", "font": "system"}, "content": {}})
        self.assertIn("data:image/jpeg;base64,", html)
        self.assertIn('class="item-cover"', html)
        self.assertNotIn("http://i0.hdslb.com/a.jpg", html)

    def test_rejects_non_image_data_uri(self):
        item = Item(
            id=stable_id("rss", "1", "https://example.com/1", "坏图"),
            source="rss",
            title="坏图",
            url="https://example.com/1",
            zone="关注",
            fetched_at="2026-12-02T08:00:00+08:00",
        )
        item.cover_data = "https://example.com/a.jpg"
        view = ViewModel(
            title="测试",
            subtitle="",
            date="2026-12-02",
            meta={"layout": "standard"},
            sections=[Section("z", "关注", [item], "")],
            footer="",
        )
        html = render_html(view, {"appearance": {"theme": "dark", "accent": "#5aa9ff"}, "content": {}})
        self.assertNotIn("https://example.com/a.jpg", html)

    def test_list_layout_skips_cover(self):
        item = Item(
            id=stable_id("rss", "1", "https://example.com/1", "清单"),
            source="rss",
            title="清单",
            url="https://example.com/1",
            summary="摘要",
            cover="https://example.com/1.jpg",
            zone="关注",
            fetched_at="2026-12-02T08:00:00+08:00",
        )
        item.cover_data = "data:image/jpeg;base64,eA=="
        view = ViewModel(
            title="测试",
            subtitle="",
            date="2026-12-02",
            meta={"layout": "list"},
            sections=[Section("z", "关注", [item], "")],
            footer="",
        )
        html = render_html(view, {"appearance": {"theme": "dark", "accent": "#5aa9ff"}, "content": {}})
        self.assertNotIn('class="item-cover"', html)
        self.assertNotIn("data:image/jpeg;base64,eA==", html)


if __name__ == "__main__":
    unittest.main()
