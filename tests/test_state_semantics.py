from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from compose import compose_view_model  # noqa: E402
from fetch import Fetcher, gather_people  # noqa: E402
from models import ReportSpec  # noqa: E402
from paths import ensure_dirs  # noqa: E402
from safe_http import Response  # noqa: E402


class StateSemanticsTests(unittest.TestCase):
    def test_304_is_revalidated_not_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            fetcher = Fetcher(workspace, ReportSpec(), {"security": {"allow_insecure_http": False}})
            url = "https://example.com/data.json"
            seeded = Response(200, {"etag": '"abc"'}, b'{"value": 1}', "application/json", url)
            with mock.patch.object(fetcher, "_request", return_value=seeded):
                fetcher.get_json(url, "none.json", "douyin_hot")
            not_modified = Response(304, {}, b"", "", url)
            with mock.patch.object(fetcher, "_request", return_value=not_modified):
                fetched = fetcher.get_json(url, "none.json", "douyin_hot")
            self.assertEqual(fetched.mode, "revalidated")
            self.assertFalse(fetched.degraded)

    def test_empty_source_is_not_configured(self):
        result = gather_people("rss", [], lambda person: ([], "", "", "", 0))
        self.assertEqual(result.mode, "not-configured")
        self.assertEqual(result.mode_counts, {})
        self.assertFalse(result.degraded)

    def test_mixed_modes_are_reported(self):
        def worker(person):
            mode = "live" if person == "a" else "stale-cache"
            return [], mode, "2026-01-01T00:00:00+00:00", "", 0

        result = gather_people("bilibili", ["a", "b"], worker)
        self.assertEqual(result.mode, "mixed")
        self.assertEqual(result.mode_counts.get("live"), 1)
        self.assertEqual(result.mode_counts.get("stale-cache"), 1)
        self.assertTrue(result.degraded)

    def test_not_configured_does_not_warn_as_offline(self):
        view = compose_view_model([], {"content": {}}, ReportSpec(), [], [], {"rss": "not-configured"})
        self.assertFalse(any(status["level"] == "error" for status in view.statuses))

    def test_mixed_status_shows_counts(self):
        view = compose_view_model(
            [],
            {"content": {}},
            ReportSpec(),
            [],
            [],
            {"bilibili": "mixed"},
            mode_counts={"bilibili": {"live": 1, "stale-cache": 9}},
        )
        text = " ".join(status["text"] for status in view.statuses)
        self.assertIn("部分订阅使用缓存", text)
        self.assertIn("在线 1", text)
        self.assertIn("缓存 9", text)


if __name__ == "__main__":
    unittest.main()
