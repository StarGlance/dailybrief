from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from models import Item, now_iso, stable_id  # noqa: E402
from store import Store  # noqa: E402


def make_item(item_id: str, title: str, url: str, source: str = "rss") -> Item:
    stamp = now_iso()
    return Item(
        id=item_id,
        source=source,
        title=title,
        url=url,
        author="作者",
        published_at=stamp,
        fetched_at=stamp,
    )


class IdentityTests(unittest.TestCase):
    def test_stable_id_ignores_title(self):
        first = stable_id("rss", "guid-1", "https://example.com/1", "标题 A")
        second = stable_id("rss", "guid-1", "https://example.com/1", "标题 B")
        self.assertEqual(first, second)
        self.assertNotEqual(
            stable_id("rss", "", "", "只有标题"),
            stable_id("rss", "", "", "另一个标题"),
        )

    def test_title_change_keeps_row_and_first_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            first = make_item(stable_id("rss", "guid-1", "https://example.com/1", "旧标题"), "旧标题", "https://example.com/1")
            store.upsert_items([first])
            with store._connection() as connection:
                before = connection.execute("SELECT id, first_seen_at FROM items").fetchall()
            second = make_item(stable_id("rss", "guid-1", "https://example.com/1", "新标题"), "新标题", "https://example.com/1")
            store.upsert_items([second])
            with store._connection() as connection:
                rows = connection.execute("SELECT id, title, first_seen_at FROM items").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], before[0]["id"])
            self.assertEqual(rows[0]["title"], "新标题")
            self.assertEqual(rows[0]["first_seen_at"], before[0]["first_seen_at"])

    def test_duplicate_url_rows_merge_into_earliest(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            stamp = now_iso()
            with store._connection() as connection:
                connection.execute(
                    "INSERT INTO items (id, source, title, url, author, published_at, fetched_at, first_seen_at, last_pushed_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    ("old-id", "rss", "旧", "https://example.com/1", "作者", stamp, stamp,
                     "2026-01-01T00:00:00+00:00", "2026-01-02T00:00:00+00:00"),
                )
                connection.execute(
                    "INSERT INTO items (id, source, title, url, author, published_at, fetched_at, first_seen_at, last_pushed_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    ("new-id", "rss", "新", "https://example.com/1", "作者", stamp, stamp,
                     "2026-01-03T00:00:00+00:00", ""),
                )
            incoming = make_item("incoming", "新", "https://example.com/1")
            store.upsert_items([incoming])
            self.assertEqual(store.last_merged, 1)
            with store._connection() as connection:
                rows = connection.execute("SELECT id, first_seen_at, last_pushed_at FROM items").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], "old-id")
            self.assertEqual(rows[0]["first_seen_at"], "2026-01-01T00:00:00+00:00")
            self.assertEqual(rows[0]["last_pushed_at"], "2026-01-02T00:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
