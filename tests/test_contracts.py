from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from compose import _in_people, compose_view_model  # noqa: E402
from config import _load_defaults, default_to_user, load_config, validate_user  # noqa: E402
from contracts import validate_instance  # noqa: E402
from models import Item, ReportSpec, normalize_item, normalize_many, now_iso, stable_id  # noqa: E402
from paths import safe_join  # noqa: E402


class ContractTests(unittest.TestCase):
    def test_schemas_are_valid_json(self):
        for path in (ROOT / "assets" / "schema").glob("*.json"):
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertIn("$schema", data, path.name)

    def test_default_user_is_valid(self):
        user = default_to_user(_load_defaults())
        self.assertEqual(validate_instance(user, "settings.schema.json"), [])
        self.assertEqual(validate_user(user), [])

    def test_invalid_setting_is_rejected(self):
        user = default_to_user(_load_defaults())
        user["外观"]["列数"] = 99
        self.assertTrue(validate_instance(user, "settings.schema.json"))
        self.assertTrue(validate_user(user))

    def test_item_contract_rejects_unknown_source(self):
        item = normalize_item({"title": "x", "url": "https://example.com/x"}, "rss")
        data = item.to_dict()
        data["source"] = "unknown"
        self.assertTrue(validate_instance(data, "contracts.schema.json", "Item"))

    def test_normalize_item(self):
        raw = {
            "bvid": "BV1xx411c7mD",
            "title": "标题",
            "author": "作者",
            "pubdate": "2026-12-02T01:20:00+00:00",
            "desc": "<b>摘要</b>",
            "url": "https://www.bilibili.com/video/BV1xx411c7mD",
        }
        item = normalize_item(raw, "bilibili", "关注")
        self.assertEqual(item.title, "标题")
        self.assertEqual(item.summary, "摘要")
        self.assertEqual(item.id, stable_id("bilibili", "BV1xx411c7mD", raw["url"], "标题"))
        self.assertEqual(item.validate(), [])

    def test_invalid_time_is_skipped_not_rewritten(self):
        items = normalize_many(
            [
                {"title": "坏时间", "url": "https://example.com/bad", "published_at": "not-a-date"},
                {"title": "好时间", "url": "https://example.com/ok", "published_at": "2026-12-02T01:20:00+00:00"},
            ],
            "rss",
            "关注",
        )
        self.assertEqual([item.title for item in items], ["好时间"])

    def test_normalize_rejects_non_http_url(self):
        item = normalize_item({"title": "x", "url": "javascript:alert(1)"}, "rss")
        self.assertEqual(item.url, "")

    def test_compose_daily(self):
        items = normalize_many(
            [
                {"word": "热榜一", "sentence_id": "h1", "url": "https://example.com/h1"},
                {"word": "热榜二", "sentence_id": "h2", "url": "https://example.com/h2"},
            ],
            "douyin_hot",
            "热榜",
        )
        items.append(normalize_item({"title": "普通更新", "url": "https://example.com/n1"}, "rss", "关注"))
        config = {"content": {"per_person": 2, "hot_limit": 10}, "people": [], "zones": ["关注"]}
        spec = ReportSpec(kind="daily", layout="standard", days=7)
        view = compose_view_model(items, config, spec, [])
        self.assertTrue(any(section.id == "hot" for section in view.sections))
        self.assertTrue(any(section.id == "digest" for section in view.sections))

    def test_source_modes_are_not_silent(self):
        from compose import compose_view_model
        from models import ReportSpec

        view = compose_view_model([], {"content": {}}, ReportSpec(), [], [], {"douyin_hot": "cache", "rss": "inbox"})
        self.assertIn("缓存", view.notice)
        self.assertIn("宿主桥", view.notice)
        levels = {status["level"] for status in view.statuses}
        self.assertIn("error", levels)
        self.assertIn("info", levels)

    def test_v3_settings_migrate(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            old = default_to_user(_load_defaults())
            old["version"] = 3
            old["内容"].pop("归档天数", None)
            old.pop("安全", None)
            (workspace / "设置.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
            config, source, warning = load_config(workspace)
            self.assertEqual(warning, "")
            self.assertFalse(config["security"]["allow_insecure_http"])
            self.assertEqual(config["content"]["archive_days"], 90)
            self.assertIn(source, ("settings", "migrated"))

    def test_path_traversal_rejected(self):
        root = ROOT.resolve()
        with self.assertRaises(Exception):
            safe_join(root, "..", "evil")

    def test_people_matching_avoids_substring_pollution(self):
        def mk(author):
            return Item(
                id=stable_id("rss", author, "", author),
                source="rss",
                title="t",
                author=author,
                published_at=now_iso(),
            )

        self.assertTrue(_in_people(mk("老师好我叫何同学"), ["何同学"]))
        self.assertTrue(_in_people(mk("示例UP主"), ["示例UP主"]))
        self.assertFalse(_in_people(mk("AB"), ["A"]))
        self.assertFalse(_in_people(mk("何同学"), ["老师好我叫何同学"]))
        self.assertFalse(_in_people(mk("何同学Plus"), ["何同学"]))

    def test_configured_match_prefers_owner_identity(self):
        from compose import _in_configured, _people_matchers

        config = {
            "people": [
                {"平台": "bilibili", "输入": "同名", "id": "1000001", "分区": "关注"},
                {"平台": "bilibili", "输入": "同名", "id": "1000002", "分区": "关注"},
            ]
        }
        matchers = _people_matchers(config)

        def build(owner_id):
            return Item(
                id=stable_id("bilibili", owner_id or "legacy", "", "t"),
                source="bilibili",
                title="t",
                author="同名",
                published_at=now_iso(),
                owner_id=owner_id,
            )

        self.assertTrue(_in_configured(build("1000002"), matchers))
        self.assertFalse(_in_configured(build("9999999"), matchers))
        self.assertTrue(_in_configured(build(""), matchers))


if __name__ == "__main__":
    unittest.main()
