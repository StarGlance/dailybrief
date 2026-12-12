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
from config import (  # noqa: E402
    ConfigError,
    add_person,
    default_to_user,
    find_people,
    load_config,
    load_defaults,
    move_person,
    remove_person,
)
from models import Item, now_iso  # noqa: E402
from paths import db_path  # noqa: E402
from store import Store  # noqa: E402


def base_config():
    return {"people": [], "zones": ["关注"]}


def make_owned_item(owner_id: str, title: str, author: str = "同名", zone: str = "关注") -> Item:
    stamp = now_iso()
    return Item(
        id="item-%s-%s" % (owner_id, title),
        source="bilibili",
        title=title,
        url="https://example.com/%s" % title,
        native_id=title,
        owner_id=owner_id,
        author=author,
        published_at=stamp,
        fetched_at=stamp,
        zone=zone,
    )


def owner_rows(workspace: Path):
    connection = sqlite3.connect(str(db_path(workspace)))
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(
            "SELECT id, owner_id, author, zone FROM items ORDER BY id"
        ).fetchall()
    finally:
        connection.close()


class PeopleIdentityTests(unittest.TestCase):
    def test_same_name_different_uid_are_two_people(self):
        config = base_config()
        first = add_person(config, name="同名", uid="1000001")
        second = add_person(config, name="同名", uid="1000002")
        self.assertEqual(len(config["people"]), 2)
        self.assertEqual(first["id"], "1000001")
        self.assertEqual(second["id"], "1000002")

    def test_same_uid_renames_instead_of_adding(self):
        config = base_config()
        add_person(config, name="旧名字", uid="1000001", zone="关注")
        again = add_person(config, name="新名字", uid="1000001", zone="科技")
        self.assertEqual(len(config["people"]), 1)
        self.assertEqual(again["输入"], "新名字")
        self.assertEqual(again["分区"], "科技")

    def test_same_name_different_rss_url_are_two_feeds(self):
        config = base_config()
        add_person(config, name="同一家", url="https://a.example.com/feed", platform="rss")
        add_person(config, name="同一家", url="https://b.example.com/feed", platform="rss")
        self.assertEqual(len(config["people"]), 2)

    def test_same_rss_url_with_tracking_is_one_feed(self):
        config = base_config()
        add_person(config, name="A", url="https://a.example.com/feed?utm_source=x", platform="rss")
        add_person(config, name="B", url="https://a.example.com/feed", platform="rss")
        self.assertEqual(len(config["people"]), 1)
        self.assertEqual(config["people"][0]["输入"], "B")

    def test_rss_requires_url(self):
        config = base_config()
        with self.assertRaises(ConfigError):
            add_person(config, name="只有名字", platform="rss")
        self.assertEqual(config["people"], [])

    def test_ambiguous_name_refuses_remove_and_move(self):
        config = base_config()
        add_person(config, name="同名", uid="1000001")
        add_person(config, name="同名", uid="1000002")
        with self.assertRaises(ConfigError):
            remove_person(config, name="同名")
        self.assertEqual(len(config["people"]), 2)
        with self.assertRaises(ConfigError):
            move_person(config, name="同名", zone="科技")
        self.assertEqual([person["分区"] for person in config["people"]], ["关注", "关注"])
        self.assertEqual(remove_person(config, uid="1000002"), 1)
        self.assertEqual([person["id"] for person in config["people"]], ["1000001"])

    def test_find_people_uses_identity_not_name(self):
        config = base_config()
        add_person(config, name="同名", uid="1000001")
        add_person(config, name="同名", uid="1000002")
        self.assertEqual(len(find_people(config, name="同名")), 2)
        self.assertEqual(len(find_people(config, uid="1000001")), 1)

    def test_cli_remove_by_url_and_ambiguous_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            base = ["--workspace", str(workspace), "--json"]
            self.assertEqual(run_cli(base + ["edit", "person", "add", "--platform", "rss",
                                             "--name", "同名", "--url", "https://a.example.com/feed"])[0], 0)
            self.assertEqual(run_cli(base + ["edit", "person", "add", "--platform", "rss",
                                             "--name", "同名", "--url", "https://b.example.com/feed"])[0], 0)

            code, out, _ = run_cli(base + ["edit", "person", "rm", "--name", "同名"])
            self.assertEqual(code, 2)
            self.assertIn("请用 --uid 或 --url", json.loads(out)["error"])

            code, out, _ = run_cli(base + ["edit", "person", "rm", "--url", "https://b.example.com/feed"])
            self.assertEqual(code, 0, out)
            people = json.loads(run_cli(base + ["show", "people"])[1])["people"]
            self.assertEqual([person["url"] for person in people], ["https://a.example.com/feed"])

    def test_cli_move_by_uid(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            base = ["--workspace", str(workspace), "--json"]
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000001"])
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000002"])
            code, out, _ = run_cli(base + ["edit", "person", "mv", "--name", "同名", "--zone", "科技"])
            self.assertEqual(code, 2, out)
            code, out, _ = run_cli(base + ["edit", "person", "mv", "--uid", "1000002", "--zone", "科技"])
            self.assertEqual(code, 0, out)
            people = json.loads(run_cli(base + ["show", "people"])[1])["people"]
            moved = {person["id"]: person["分区"] for person in people}
            self.assertEqual(moved, {"1000001": "关注", "1000002": "科技"})

    def test_same_name_delete_only_touches_target_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            base = ["--workspace", str(workspace), "--json"]
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000001"])
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000002"])
            store = Store(workspace)
            store.init()
            store.upsert_items([make_owned_item("1000001", "视频A"), make_owned_item("1000002", "视频B")])

            code, out, err = run_cli(base + ["edit", "person", "rm", "--uid", "1000001"])
            self.assertEqual(code, 0, out + err)
            self.assertEqual([row["owner_id"] for row in owner_rows(workspace)], ["1000002"])
            people = json.loads(run_cli(base + ["show", "people"])[1])["people"]
            self.assertEqual([person["id"] for person in people], ["1000002"])

    def test_same_name_move_only_touches_target_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            base = ["--workspace", str(workspace), "--json"]
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000001"])
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000002"])
            store = Store(workspace)
            store.init()
            store.upsert_items([make_owned_item("1000001", "视频A"), make_owned_item("1000002", "视频B")])

            code, out, err = run_cli(base + ["edit", "person", "mv", "--uid", "1000002", "--zone", "科技"])
            self.assertEqual(code, 0, out + err)
            zones = {row["owner_id"]: row["zone"] for row in owner_rows(workspace)}
            self.assertEqual(zones, {"1000001": "关注", "1000002": "科技"})

    def test_legacy_rows_survive_ambiguous_name_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            base = ["--workspace", str(workspace), "--json"]
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000001"])
            run_cli(base + ["edit", "person", "add", "--name", "同名", "--uid", "1000002"])
            store = Store(workspace)
            store.init()
            store.upsert_items([make_owned_item("", "旧视频")])

            code, out, err = run_cli(base + ["edit", "person", "rm", "--uid", "1000001"])
            self.assertEqual(code, 0, out + err)
            self.assertIn("旧条目按名称无法安全清理", json.loads(out)["message"])
            self.assertEqual([row["owner_id"] for row in owner_rows(workspace)], [""])

    def test_legacy_rows_removed_when_name_is_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            base = ["--workspace", str(workspace), "--json"]
            run_cli(base + ["edit", "person", "add", "--name", "唯一UP", "--uid", "1000001"])
            store = Store(workspace)
            store.init()
            store.upsert_items([make_owned_item("", "旧视频", author="唯一UP")])

            code, out, err = run_cli(base + ["edit", "person", "rm", "--uid", "1000001"])
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("旧条目按名称无法安全清理", json.loads(out)["message"])
            self.assertEqual(owner_rows(workspace), [])

    def test_find_people_accepts_space_url_variants(self):
        config = base_config()
        add_person(config, name="同名", uid="1000001")
        for value in (
            "1000001",
            "https://space.bilibili.com/1000001",
            "https://space.bilibili.com/1000001?spm_id_from=333.1007",
        ):
            self.assertEqual(len(find_people(config, url=value)), 1, value)

    def test_hand_edited_name_only_follow_warns_without_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            workspace.mkdir()
            user = default_to_user(load_defaults())
            user["关注"] = [{"平台": "bilibili", "输入": "只有名字", "分区": "关注"}]
            (workspace / "设置.json").write_text(json.dumps(user, ensure_ascii=False), encoding="utf-8")

            config, source, warning = load_config(workspace)
            self.assertEqual(source, "settings")
            self.assertEqual(len(config["people"]), 1)
            self.assertIn("关注身份不完整", warning)

            code, out, _ = run_cli(
                ["--workspace", str(workspace), "--json", "edit", "person", "add", "--name", "新人", "--uid", "1000003"]
            )
            self.assertEqual(code, 2)
            self.assertIn("UID", json.loads(out)["error"])
            self.assertEqual(len(load_config(workspace)[0]["people"]), 1)


if __name__ == "__main__":
    unittest.main()
