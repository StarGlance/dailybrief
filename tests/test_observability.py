from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import cli  # noqa: E402
import support  # noqa: E402
from support import run_cli  # noqa: E402
from compose import compose_view_model  # noqa: E402
from models import Item, ReportSpec, now_iso  # noqa: E402
from render import render_html  # noqa: E402


class FreshnessTests(unittest.TestCase):
    def test_cached_only_mixed_is_not_live(self):
        freshness = cli.summarize_freshness(
            [
                {
                    "source": "bilibili",
                    "mode": "mixed",
                    "checked_at": "2026-12-12T00:00:00+00:00",
                    "mode_counts": {"cache": 3, "stale-cache": 1},
                }
            ]
        )
        self.assertEqual(freshness["live"], [])
        self.assertEqual(freshness["cached"], ["bilibili"])
        self.assertEqual(freshness["last_live_at"], "")

    def test_mixed_with_online_counts_is_live(self):
        freshness = cli.summarize_freshness(
            [
                {
                    "source": "rss",
                    "mode": "mixed",
                    "checked_at": "2026-12-12T01:00:00+00:00",
                    "mode_counts": {"live": 1, "cache": 2},
                }
            ]
        )
        self.assertEqual(freshness["live"], ["rss"])
        self.assertEqual(freshness["cached"], ["rss"])
        self.assertEqual(freshness["last_live_at"], "2026-12-12T01:00:00+00:00")

    def test_plain_cache_source_is_cached(self):
        freshness = cli.summarize_freshness(
            [{"source": "douyin_hot", "mode": "stale-cache", "checked_at": "x"}]
        )
        self.assertEqual(freshness["live"], [])
        self.assertEqual(freshness["cached"], ["douyin_hot"])
        self.assertEqual(freshness["last_live_at"], "")

    def test_compose_reports_offline_for_cached_only_mixed(self):
        view = compose_view_model(
            [],
            {"content": {}},
            ReportSpec(),
            [],
            [],
            {"rss": "mixed"},
            mode_counts={"rss": {"cache": 4, "stale-cache": 1}},
        )
        text = " ".join(status["text"] for status in view.statuses)
        self.assertIn("本次未联网成功", text)
        self.assertIn("在线 0", text)

    def test_compose_stays_quiet_when_mixed_has_online(self):
        view = compose_view_model(
            [],
            {"content": {}},
            ReportSpec(),
            [],
            [],
            {"rss": "mixed"},
            mode_counts={"rss": {"live": 1, "cache": 1}},
        )
        text = " ".join(status["text"] for status in view.statuses)
        self.assertNotIn("本次未联网成功", text)


class PartialRunTests(unittest.TestCase):
    def test_push_failure_marks_partial_but_keeps_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            args = [
                "--workspace",
                str(workspace),
                "run",
                "--fixtures",
                str(fixtures),
                "--out",
                str(out_dir),
                "--json",
            ]
            with mock.patch.object(cli.Store, "mark_pushed", side_effect=RuntimeError("db locked")):
                code, out, err = run_cli(args)
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertTrue(data["partial"])
            self.assertEqual(data["push_state"], "failed")
            self.assertTrue((out_dir / "信息总结.html").exists())

    def test_clean_run_is_not_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            code, out, err = run_cli(
                [
                    "--workspace",
                    str(workspace),
                    "run",
                    "--fixtures",
                    str(fixtures),
                    "--out",
                    str(out_dir),
                    "--json",
                ]
            )
            self.assertEqual(code, 0, err)
            self.assertFalse(json.loads(out)["partial"])


class FreshDoctorTests(unittest.TestCase):
    def test_fresh_workspace_check_passes_without_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            code, out, err = run_cli(
                ["--workspace", str(workspace), "doctor", "check", "--json"]
            )
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            checks = {item["name"]: item for item in data["checks"]}
            self.assertTrue(checks["运行时目录"]["ok"], checks["运行时目录"])
            self.assertIn("尚未初始化", checks["运行时目录"]["detail"])
            self.assertTrue(data["ok"])


class WordingTests(unittest.TestCase):
    def test_rendered_search_page_uses_new_labels(self):
        item = Item(
            id="x1",
            source="rss",
            title="机器人新闻",
            url="https://example.com/a",
            author="作者",
            published_at=now_iso(),
        )
        view = compose_view_model(
            [item],
            {"content": {}},
            ReportSpec(kind="search", query="机器人"),
            [],
            [],
            {"rss": "mixed"},
            mode_counts={"rss": {"cache": 1}},
        )
        html = render_html(view, {"appearance": {}, "content": {}})
        self.assertIn("筛选内容", html)
        self.assertNotIn("定向搜索", html)
        self.assertNotIn("下轮", html)
        self.assertIn("本次未联网成功", html)

    def test_skipped_status_does_not_promise_next_round(self):
        view = compose_view_model(
            [], {"content": {}}, ReportSpec(days=7), [], [], {"rss": "live"}, skipped=3
        )
        text = " ".join(status["text"] for status in view.statuses)
        self.assertIn("本次未覆盖", text)
        self.assertNotIn("下轮", text)

    def test_manual_documents_304_as_revalidated_only(self):
        manual = (ROOT / "references" / "manual.md").read_text(encoding="utf-8")
        self.assertIn("revalidated", manual)
        self.assertNotIn("标 cache", manual)


class DoctorStateTests(unittest.TestCase):
    def test_deleted_runtime_dir_is_reported(self):
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            code, _, err = run_cli(
                ["--workspace", str(workspace), "edit", "person", "add", "--name", "UP", "--uid", "1000001", "--json"]
            )
            self.assertEqual(code, 0, err)
            state = workspace / ".news-summary"
            self.assertTrue(state.exists())
            shutil.rmtree(state)
            code, out, err = run_cli(["--workspace", str(workspace), "doctor", "check", "--json"])
            self.assertEqual(code, 1, err)
            data = json.loads(out)
            checks = {item["name"]: item for item in data["checks"]}
            self.assertFalse(checks["运行时目录"]["ok"])
            self.assertIn("可能已被删除", checks["运行时目录"]["detail"])

    def test_doctor_reports_identity_gap_without_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            code, _, err = run_cli(["--workspace", str(workspace), "doctor", "check", "--fix", "--json"])
            self.assertEqual(code, 0, err)
            settings = workspace / "设置.json"
            user = json.loads(settings.read_text(encoding="utf-8"))
            user["关注"] = [{"平台": "bilibili", "输入": "只有名字", "分区": "关注"}]
            settings.write_text(json.dumps(user, ensure_ascii=False), encoding="utf-8")
            code, out, err = run_cli(["--workspace", str(workspace), "doctor", "check", "--json"])
            self.assertEqual(code, 0, err)
            checks = {item["name"]: item for item in json.loads(out)["checks"]}
            self.assertTrue(checks["关注身份"]["ok"])
            self.assertIn("UID", checks["关注身份"]["detail"])
            self.assertTrue(checks["设置"]["ok"])

    def test_release_mode_requires_manifest(self):
        import doctor as doctor_module

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            assets = Path(tmp) / "skill" / "assets"
            (assets / "schema").mkdir(parents=True)
            (assets / "template.html").write_text("<html></html>", encoding="utf-8")
            with mock.patch.object(doctor_module, "ASSETS_DIR", assets):
                relaxed = doctor_module.check(workspace, release=False)
                strict = doctor_module.check(workspace, release=True)
            relaxed_checks = {item["name"]: item for item in relaxed["checks"]}
            strict_checks = {item["name"]: item for item in strict["checks"]}
            self.assertTrue(relaxed_checks["发布清单"]["ok"], relaxed_checks["发布清单"])
            self.assertFalse(strict_checks["发布清单"]["ok"])
            self.assertIn("manifest.json", strict_checks["发布清单"]["detail"])


if __name__ == "__main__":
    unittest.main()
