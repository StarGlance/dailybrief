from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from models import Item, now_iso  # noqa: E402
from paths import db_path, ensure_dirs  # noqa: E402
from store import Store  # noqa: E402


def make_item(index: int, source: str = "rss", author: str = "作者") -> Item:
    stamp = now_iso()
    return Item(
        id="item-%04d" % index,
        source=source,
        title="标题 %d" % index,
        author=author,
        published_at=stamp,
        fetched_at=stamp,
    )


class FreshnessTests(unittest.TestCase):
    def test_upsert_preserves_first_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            store = Store(workspace)
            store.init()
            item = make_item(1)
            store.upsert_items([item])
            connection = sqlite3.connect(str(db_path(workspace)))
            try:
                first = connection.execute(
                    "SELECT first_seen_at FROM items WHERE id = ?", (item.id,)
                ).fetchone()[0]
            finally:
                connection.close()
            item.fetched_at = now_iso()
            store.upsert_items([item])
            connection = sqlite3.connect(str(db_path(workspace)))
            try:
                again = connection.execute(
                    "SELECT first_seen_at FROM items WHERE id = ?", (item.id,)
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(first, again)

    def test_new_is_known_before_upsert_plus_unpushed(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            store = Store(workspace)
            store.init()
            known_before = store.known_ids()
            self.assertEqual(known_before, set())
            store.upsert_items([make_item(1), make_item(2)])
            self.assertEqual(store.known_ids(), {"item-0001", "item-0002"})
            self.assertEqual(store.unpushed_ids(7), {"item-0001", "item-0002"})

            store.mark_pushed(["item-0001"], now_iso())
            self.assertEqual(store.unpushed_ids(7), {"item-0002"})

    def test_mark_pushed_chunks_large_sets(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            store = Store(workspace)
            store.init()
            items = [make_item(index) for index in range(600)]
            store.upsert_items(items)
            changed = store.mark_pushed([item.id for item in items], now_iso())
            self.assertEqual(changed, 600)
            self.assertEqual(store.unpushed_ids(7), set())

    def test_migration_adds_columns_and_backfills(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            path = db_path(workspace)
            connection = sqlite3.connect(str(path))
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
                INSERT INTO meta(key, value) VALUES('schema_version', '4');
                """
            )
            stamp = now_iso()
            connection.execute(
                "INSERT INTO items(id, source, title, published_at, fetched_at) VALUES (?,?,?,?,?)",
                ("legacy", "rss", "旧条目", stamp, stamp),
            )
            connection.commit()
            connection.close()

            store = Store(workspace)
            store.init()
            check = sqlite3.connect(str(path))
            try:
                columns = {row[1] for row in check.execute("PRAGMA table_info(items)")}
                self.assertIn("first_seen_at", columns)
                self.assertIn("last_pushed_at", columns)
                row = check.execute(
                    "SELECT first_seen_at, last_pushed_at FROM items WHERE id='legacy'"
                ).fetchone()
                self.assertEqual(row[0], stamp)
                self.assertEqual(row[1], stamp)
                version = check.execute(
                    "SELECT value FROM meta WHERE key='schema_version'"
                ).fetchone()[0]
                self.assertEqual(str(version), "7")
            finally:
                check.close()
            # Legacy rows are already delivered: they must not look new.
            self.assertEqual(store.unpushed_ids(7), set())

    def test_schema6_database_migrates_to_7_without_backfill(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            path = db_path(workspace)
            connection = sqlite3.connect(str(path))
            connection.executescript(
                """
                CREATE TABLE items (
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
                    url TEXT NOT NULL DEFAULT '', native_id TEXT NOT NULL DEFAULT '',
                    url_key TEXT NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
                    cover TEXT NOT NULL DEFAULT '', zone TEXT NOT NULL DEFAULT '关注',
                    fetched_at TEXT NOT NULL, first_seen_at TEXT NOT NULL DEFAULT '',
                    last_pushed_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '',
                    ok INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '');
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                INSERT INTO meta(key, value) VALUES('schema_version', '6');
                """
            )
            stamp = now_iso()
            connection.execute(
                "INSERT INTO items(id, source, title, url, url_key, native_id, published_at,"
                " fetched_at, first_seen_at, last_pushed_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("legacy-6", "rss", "旧条目", "https://example.com/a", "https://example.com/a",
                 "guid-1", stamp, stamp, stamp, stamp),
            )
            connection.commit()
            connection.close()

            store = Store(workspace)
            store.init()
            self.assertEqual(store.schema_version(), 7)
            check = sqlite3.connect(str(path))
            try:
                columns = {row[1] for row in check.execute("PRAGMA table_info(items)")}
                self.assertIn("owner_id", columns)
                row = check.execute("SELECT owner_id FROM items WHERE id='legacy-6'").fetchone()
                self.assertEqual(row[0], "")
                indexes = {row[1] for row in check.execute("PRAGMA index_list(items)")}
                self.assertIn("idx_items_source_owner", indexes)
            finally:
                check.close()


if __name__ == "__main__":
    unittest.main()
