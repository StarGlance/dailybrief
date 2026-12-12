from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from models import Item, normalize_url, now_iso, stable_id  # noqa: E402
from paths import db_path, ensure_dirs  # noqa: E402
from store import SCHEMA_VERSION, Store  # noqa: E402


def make_item(native_id: str, url: str, title: str, item_id: str = "", source: str = "rss") -> Item:
    stamp = now_iso()
    return Item(
        id=item_id or stable_id(source, native_id, url, title),
        source=source,
        title=title,
        url=url,
        native_id=native_id,
        author="作者",
        published_at=stamp,
        fetched_at=stamp,
    )


class IdentityV2Tests(unittest.TestCase):
    def test_stable_id_priority(self):
        # native id beats URL and title
        self.assertEqual(
            stable_id("rss", "guid-1", "https://example.com/a", "A"),
            stable_id("rss", "guid-1", "https://example.com/b", "B"),
        )
        # normalized URL beats title, and ignores tracking noise
        self.assertEqual(
            stable_id("rss", "", "https://Example.com/a?utm_source=x&b=2&a=1", "A"),
            stable_id("rss", "", "https://example.com/a?a=1&b=2#frag", "B"),
        )
        # no native id, no URL: content hash, then title
        self.assertNotEqual(
            stable_id("douyin_hot", "", "", "热词", "摘要一"),
            stable_id("douyin_hot", "", "", "热词", "摘要二"),
        )
        self.assertNotEqual(
            stable_id("douyin_hot", "", "", "热词一"),
            stable_id("douyin_hot", "", "", "热词二"),
        )

    def test_normalize_url_drops_tracking_and_sorts(self):
        self.assertEqual(
            normalize_url("HTTPS://Example.COM:443/p?b=2&utm_medium=x&a=1&spm_id_from=333"),
            "https://example.com/p?a=1&b=2",
        )
        self.assertEqual(normalize_url(""), "")

    def test_same_native_id_with_new_id_is_adopted(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            legacy = make_item("guid-1", "https://example.com/old", "旧标题", item_id="legacy-id")
            store.upsert_items([legacy])
            incoming = make_item("guid-1", "https://example.com/new", "新标题")
            self.assertNotEqual(incoming.id, "legacy-id")
            store.upsert_items([incoming])
            self.assertEqual(incoming.id, "legacy-id")
            with store._connection() as connection:
                rows = connection.execute(
                    "SELECT id, title, url, native_id, url_key FROM items"
                ).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["title"], "新标题")
            self.assertEqual(rows[0]["url"], "https://example.com/new")
            self.assertEqual(rows[0]["native_id"], "guid-1")
            self.assertEqual(rows[0]["url_key"], "https://example.com/new")

    def test_legacy_row_without_native_id_is_adopted_by_url_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            connection = sqlite3.connect(str(db_path(workspace)))
            connection.executescript(
                """
                CREATE TABLE items (
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
                    url TEXT NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
                    cover TEXT NOT NULL DEFAULT '', zone TEXT NOT NULL DEFAULT '关注',
                    fetched_at TEXT NOT NULL
                );
                CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '',
                    ok INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '');
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                INSERT INTO meta(key, value) VALUES('schema_version', '5');
                """
            )
            stamp = now_iso()
            connection.execute(
                "INSERT INTO items(id, source, title, url, published_at, fetched_at) VALUES (?,?,?,?,?,?)",
                ("legacy", "rss", "旧条目", "https://example.com/a?utm_source=feed", stamp, stamp),
            )
            connection.commit()
            connection.close()

            store = Store(workspace)
            store.init()
            self.assertEqual(store.schema_version(), SCHEMA_VERSION)
            with store._connection() as check:
                row = check.execute("SELECT url_key, native_id FROM items WHERE id='legacy'").fetchone()
            self.assertEqual(row["url_key"], "https://example.com/a")
            self.assertEqual(row["native_id"], "")

            first = make_item("guid-9", "https://example.com/a", "改写后的标题")
            store.upsert_items([first])
            self.assertEqual(first.id, "legacy")
            second = make_item("guid-9", "https://example.com/a-moved", "标题又变了")
            store.upsert_items([second])
            self.assertEqual(second.id, "legacy")
            with store._connection() as check:
                rows = check.execute("SELECT id, url, native_id FROM items").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["url"], "https://example.com/a-moved")
            self.assertEqual(rows[0]["native_id"], "guid-9")

    def test_duplicate_native_id_rows_merge_into_earliest(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            stamp = now_iso()
            with store._connection() as connection:
                for item_id, first_seen, pushed in (
                    ("old-id", "2026-01-01T00:00:00+00:00", "2026-01-02T00:00:00+00:00"),
                    ("new-id", "2026-01-03T00:00:00+00:00", "2026-01-05T00:00:00+00:00"),
                ):
                    connection.execute(
                        "INSERT INTO items (id, source, title, url, author, published_at, fetched_at,"
                        " first_seen_at, last_pushed_at, native_id, url_key)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (item_id, "rss", "旧", "https://example.com/1", "作者", stamp, stamp,
                         first_seen, pushed, "guid-1", "https://example.com/1"),
                    )
            incoming = make_item("guid-1", "https://example.com/1", "新")
            store.upsert_items([incoming])
            self.assertEqual(store.last_merged, 1)
            self.assertEqual(incoming.id, "old-id")
            with store._connection() as connection:
                rows = connection.execute(
                    "SELECT id, first_seen_at, last_pushed_at FROM items"
                ).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["first_seen_at"], "2026-01-01T00:00:00+00:00")
            self.assertEqual(rows[0]["last_pushed_at"], "2026-01-05T00:00:00+00:00")

    def test_multi_key_legacy_rows_merge_through_one_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            stamp = now_iso()
            with store._connection() as connection:
                for item_id, native_id, url, first_seen, pushed in (
                    ("old-a", "guid-1", "https://example.com/1", "2026-01-01T00:00:00+00:00", "2026-01-02T00:00:00+00:00"),
                    ("old-b", "", "https://example.com/2", "2026-01-03T00:00:00+00:00", "2026-01-05T00:00:00+00:00"),
                ):
                    connection.execute(
                        "INSERT INTO items (id, source, title, url, url_key, author, published_at, fetched_at,"
                        " first_seen_at, last_pushed_at, native_id)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (item_id, "rss", "旧", url, url, "作者", stamp, stamp, first_seen, pushed, native_id),
                    )
            incoming = make_item("guid-1", "https://example.com/2", "新")
            store.upsert_items([incoming])
            self.assertEqual(store.last_merged, 1)
            self.assertEqual(incoming.id, "old-a")
            with store._connection() as connection:
                rows = connection.execute(
                    "SELECT id, url, native_id, first_seen_at, last_pushed_at FROM items"
                ).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], "old-a")
            self.assertEqual(rows[0]["url"], "https://example.com/2")
            self.assertEqual(rows[0]["native_id"], "guid-1")
            self.assertEqual(rows[0]["first_seen_at"], "2026-01-01T00:00:00+00:00")
            self.assertEqual(rows[0]["last_pushed_at"], "2026-01-05T00:00:00+00:00")

    def test_owner_id_is_written_and_never_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            item = make_item("guid-7", "https://example.com/7", "标题")
            item.owner_id = "1000001"
            store.upsert_items([item])
            again = make_item("guid-7", "https://example.com/7", "标题")
            store.upsert_items([again])
            with store._connection() as connection:
                row = connection.execute(
                    "SELECT owner_id FROM items WHERE id = ?", (item.id,)
                ).fetchone()
            self.assertEqual(row["owner_id"], "1000001")

    def test_two_items_reaching_one_component_keep_a_single_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            stamp = now_iso()
            with store._connection() as connection:
                for item_id, first_seen in (
                    ("old-a", "2026-01-01T00:00:00+00:00"),
                    ("old-b", "2026-01-02T00:00:00+00:00"),
                ):
                    connection.execute(
                        "INSERT INTO items (id, source, title, url, url_key, author, published_at, fetched_at,"
                        " first_seen_at, last_pushed_at, native_id)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (item_id, "rss", "旧", "https://example.com/1", "https://example.com/1",
                         "作者", stamp, stamp, first_seen, first_seen, "guid-1"),
                    )
            first = make_item("guid-1", "https://example.com/1", "新一")
            second = make_item("guid-1", "https://example.com/2", "新二")
            store.upsert_items([first, second])
            self.assertEqual(store.last_merged, 1)
            self.assertEqual(first.id, "old-a")
            self.assertEqual(second.id, "old-a")
            with store._connection() as connection:
                rows = connection.execute("SELECT id FROM items").fetchall()
            self.assertEqual([row["id"] for row in rows], ["old-a"])


if __name__ == "__main__":
    unittest.main()
