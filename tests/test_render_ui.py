from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from compose import compose_view_model  # noqa: E402
from models import Item, ReportSpec, now_iso  # noqa: E402
from render import render_html  # noqa: E402


def build():
    stamp = now_iso()
    hot = Item(id="hot-1", source="douyin_hot", title="热榜词", zone="热榜", published_at=stamp, is_new=True)
    article = Item(
        id="rss-1",
        source="rss",
        title="一篇文章",
        url="https://example.com/post",
        author="作者",
        published_at=stamp,
        summary="摘要内容",
    )
    config = {
        "appearance": {"theme": "dark", "accent": "#5aa9ff", "font": "system", "columns": 2},
        "content": {"title": "信息总结", "hot_limit": 10, "per_person": 2},
        "people": [],
        "zones": ["关注"],
    }
    spec = ReportSpec(kind="daily", layout="standard", days=7)
    view = compose_view_model(
        [hot, article],
        config,
        spec,
        errors=["RSS：HTTP 429"],
        degraded=["rss"],
        source_modes={"douyin_hot": "live", "rss": "cache"},
        new_ids={hot.id},
    )
    return render_html(view, config), view


class RenderUiTests(unittest.TestCase):
    def test_all_placeholders_replaced(self):
        html, _ = build()
        self.assertNotIn("{{", html)

    def test_csp_and_no_external_assets(self):
        html, _ = build()
        self.assertIn("default-src 'none'", html)
        self.assertIn("img-src data:", html)
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("@import", html)
        self.assertNotIn('src="http', html)
        self.assertNotIn("<link", html.lower())

    def test_status_levels_and_new_badge(self):
        html, view = build()
        self.assertIn("status--warn", html)
        self.assertEqual(html.count('<span class="badge-new">'), 1)
        self.assertTrue(any(status["level"] == "warn" for status in view.statuses))

    def test_toc_matches_sections(self):
        html, view = build()
        self.assertIn('class="toc"', html)
        for section in view.sections:
            if section.items:
                self.assertIn('href="#%s"' % section.id, html)
                self.assertIn('id="%s"' % section.id, html)

    def test_responsive_and_accessibility_hooks(self):
        html, _ = build()
        for token in (
            "prefers-reduced-motion",
            "prefers-reduced-transparency",
            "prefers-contrast",
            "focus-visible",
            "@media (max-width:32.5rem)",
        ):
            self.assertIn(token, html)
        self.assertIn("aria-labelledby", html)

    def test_size_under_limit(self):
        html, _ = build()
        self.assertLess(len(html.encode("utf-8")), 5 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
