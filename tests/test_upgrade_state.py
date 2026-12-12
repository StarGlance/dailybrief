from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from support import run_cli  # noqa: E402
import fetch  # noqa: E402
import models  # noqa: E402
from config import SETTINGS_VERSION, default_to_user, load_config, load_defaults  # noqa: E402
from paths import db_path, ensure_dirs, settings_path  # noqa: E402
from sources import douyin_hot  # noqa: E402
from store import SCHEMA_VERSION  # noqa: E402


def status(workspace: Path):
    code, out, err = run_cli(["--workspace", str(workspace), "show", "status", "--json"])
    return code, json.loads(out)


def make_legacy_db(workspace: Path) -> None:
    ensure_dirs(workspace)
    connection = sqlite3.connect(str(db_path(workspace)))
    try:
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
        stamp = "2026-12-01T00:00:00+00:00"
        connection.execute(
            "INSERT INTO items(id, source, title, published_at, fetched_at) VALUES (?,?,?,?,?)",
            ("legacy-1", "rss", "旧条目", stamp, stamp),
        )
        connection.commit()
    finally:
        connection.close()


class UpgradeStateTests(unittest.TestCase):
    def test_status_reports_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            code, data = status(workspace)
            self.assertEqual(code, 0)
            self.assertIsNone(data["db_schema"])
            self.assertIsNone(data["settings_version"])
            self.assertEqual(data["menu_version"], 4)

            run_cli(["--workspace", str(workspace), "doctor", "--fix", "--json"])
            code, data = status(workspace)
            self.assertEqual(code, 0)
            self.assertEqual(data["db_schema"], SCHEMA_VERSION)
            self.assertEqual(data["settings_version"], SETTINGS_VERSION)

    def test_doctor_migration_state_ok_on_fresh_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            _, out, _ = run_cli(["--workspace", str(workspace), "doctor", "--fix", "--json"])
            data = json.loads(out)
            checks = {item["name"]: item for item in data["checks"]}
            self.assertIn("迁移状态", checks)
            self.assertTrue(checks["迁移状态"]["ok"], checks["迁移状态"]["detail"])

    def test_v3_settings_and_schema4_db_migrate(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            make_legacy_db(workspace)
            user = default_to_user(load_defaults())
            user["version"] = 3
            user["内容"].pop("归档天数", None)
            user.pop("安全", None)
            settings_path(workspace).write_text(
                json.dumps(user, ensure_ascii=False), encoding="utf-8"
            )

            _, out, _ = run_cli(["--workspace", str(workspace), "doctor", "--fix", "--json"])
            data = json.loads(out)
            checks = {item["name"]: item for item in data["checks"]}
            self.assertTrue(checks["迁移状态"]["ok"], checks["迁移状态"]["detail"])
            code, data = status(workspace)
            self.assertEqual(data["db_schema"], SCHEMA_VERSION)
            self.assertEqual(data["settings_version"], SETTINGS_VERSION)
            self.assertEqual(data["items"], 1)

    def test_fix_keeps_name_only_settings_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            user = default_to_user(load_defaults())
            user["version"] = 3
            user["内容"].pop("归档天数", None)
            user.pop("安全", None)
            user["关注"] = [{"平台": "bilibili", "输入": "只有名字", "分区": "关注"}]
            settings_path(workspace).parent.mkdir(parents=True, exist_ok=True)
            settings_path(workspace).write_text(json.dumps(user, ensure_ascii=False), encoding="utf-8")
            before = settings_path(workspace).read_text(encoding="utf-8")

            _, out, _ = run_cli(["--workspace", str(workspace), "doctor", "--fix", "--json"])
            checks = {item["name"]: item for item in json.loads(out)["checks"]}
            self.assertFalse(checks["设置迁移"]["ok"], checks["设置迁移"])
            self.assertEqual(settings_path(workspace).read_text(encoding="utf-8"), before)
            self.assertEqual(len(load_config(workspace)[0]["people"]), 1)

    def test_degraded_modes_has_single_source(self):
        self.assertIs(fetch.DEGRADED_MODES, models.DEGRADED_MODES)
        self.assertIs(douyin_hot.DEGRADED_MODES, models.DEGRADED_MODES)


if __name__ == "__main__":
    unittest.main()
