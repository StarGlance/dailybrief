from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from models import Item, now_iso  # noqa: E402
from store import FileLock, Store, StoreError  # noqa: E402


def make_item(index: int = 1) -> Item:
    return Item(
        id="item-%d" % index,
        source="douyin_hot",
        title="标题 %d" % index,
        url="https://example.com/%d" % index,
        author="作者",
        published_at=now_iso(),
        summary="摘要",
        zone="热榜",
    )


class StoreTests(unittest.TestCase):
    def test_upsert_query_and_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            self.assertEqual(store.upsert_items([make_item(1), make_item(2)]), 2)
            self.assertEqual(store.count(), 2)
            rows = store.query_items(since_days=7, limit=1)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].title, "标题 2")

    def test_upsert_keeps_all_items_up_to_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            store.upsert_items([make_item(i) for i in range(250)])
            self.assertEqual(store.count(), 250)

    def test_lock_excludes_second_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = FileLock(Path(tmp), timeout=0.3)
            with first:
                with self.assertRaises(StoreError):
                    with FileLock(Path(tmp), timeout=0.3):
                        pass

    def test_snapshot_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            store = Store(workspace)
            store.init()
            store.upsert_items([make_item(1)])
            snapshot = store.snapshot()
            self.assertTrue(snapshot.exists())
            store.upsert_items([make_item(2)])
            self.assertEqual(store.count(), 2)
            store.restore(snapshot.name)
            self.assertEqual(store.count(), 1)

    def test_author_and_zone_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            store.upsert_items([make_item(1)])
            store.update_author_zone("作者", "科技")
            self.assertEqual(store.query_items(7)[0].zone, "科技")
            store.update_zone("科技", "数码")
            self.assertEqual(store.query_items(7)[0].zone, "数码")
            self.assertEqual(store.delete_author("作者"), 1)
            self.assertEqual(store.count(), 0)

    def test_migration_backup_is_integrity_checked(self):
        import sqlite3
        from store import db_path

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            store = Store(workspace)
            store.init()
            store.upsert_items([make_item(1)])
            connection = sqlite3.connect(str(db_path(workspace)))
            try:
                connection.execute("UPDATE meta SET value='3' WHERE key='schema_version'")
                connection.commit()
            finally:
                connection.close()
            store.init()
            backups = store.list_snapshots()
            self.assertTrue(backups)
            check = sqlite3.connect(str(backups[-1]))
            try:
                self.assertEqual(check.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(check.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)
            finally:
                check.close()

    def test_refuses_future_schema_instead_of_downgrading(self):
        import sqlite3
        from store import db_path

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            store = Store(workspace)
            store.init()
            connection = sqlite3.connect(str(db_path(workspace)))
            try:
                connection.execute("UPDATE meta SET value='99' WHERE key='schema_version'")
                connection.commit()
            finally:
                connection.close()
            with self.assertRaises(StoreError):
                store.init()

    def test_query_has_hard_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            for start in range(0, 2100, 100):
                store.upsert_items([make_item(i) for i in range(start, start + 100)])
            self.assertEqual(len(store.query_items(7)), 2000)

    def test_run_detail_stays_valid_json(self):
        import json

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            huge = {"items": 1, "errors": ["x" * 1000] * 20, "sources": [{"source": "rss", "items": [{}] * 500}] * 20}
            store.record_run(now_iso(), "daily", False, huge)
            detail = store.last_run()["detail"]
            self.assertIsInstance(detail, dict)
            self.assertTrue(detail.get("truncated"))
            json.dumps(detail)

    def test_prune_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            for index in range(5):
                store.record_run(now_iso(), "daily", True, {"n": index})
            self.assertGreaterEqual(store.prune_runs(2), 0)
            self.assertIsNotNone(store.last_run())


if __name__ == "__main__":
    unittest.main()
