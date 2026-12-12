from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import entry  # noqa: E402
import support  # noqa: E402
from support import run_cli  # noqa: E402


class EntryTests(unittest.TestCase):
    def test_fresh_run_only_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "fresh"
            code, out, _ = run_cli(["--workspace", str(workspace), "run", "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["status"], "onboarding")
            self.assertFalse(data["generated"])
            self.assertIn("1｜今日日报", data["menu"])
            self.assertIn("8｜更多", data["menu"])
            self.assertFalse((workspace / ".news-summary" / "news.db").exists())
            self.assertFalse(entry.is_onboarded(workspace))

    def test_fresh_run_never_marks_onboarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "fresh-twice"
            for _ in range(2):
                code, out, _ = run_cli(["--workspace", str(workspace), "run"])
                self.assertEqual(code, 0)
                self.assertIn("8｜更多", out)
                self.assertFalse(entry.is_onboarded(workspace))

    def test_menu_then_generate(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            code, out, _ = run_cli(["--workspace", str(workspace), "entry"])
            self.assertEqual(code, 0)
            self.assertIn("8｜更多", out)
            self.assertTrue(entry.is_onboarded(workspace))
            code, _, err = run_cli(
                ["--workspace", str(workspace), "run", "--fixtures", str(fixtures),
                 "--out", str(out_dir)]
            )
            self.assertEqual(code, 0, err)
            self.assertTrue((out_dir / "信息总结.html").exists())

    def test_fresh_force_without_env_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "forced-fresh"
            out_dir = Path(tmp) / "out"
            code, out, _ = run_cli(
                ["--workspace", str(workspace), "run", "--force", "--fixtures",
                 str(support.make_fixtures(Path(tmp) / "fixtures")),
                 "--out", str(out_dir), "--json"]
            )
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertFalse(data["generated"])
            self.assertEqual(data["status"], "onboarding")
            self.assertTrue(data.get("must_stop"))
            self.assertFalse((out_dir / "信息总结.html").exists())

    def test_fresh_force_with_env_generates(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "forced-env"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            with mock.patch.dict(os.environ, {"NEWS_SUMMARY_ALLOW_FORCE": "1"}):
                code, out, _ = run_cli(
                    ["--workspace", str(workspace), "run", "--force",
                     "--fixtures", str(fixtures), "--out", str(out_dir), "--json"]
                )
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(out)["generated"])
            self.assertTrue((out_dir / "信息总结.html").exists())

    def test_onboarded_force_generates(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "forced-onboarded"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            code, out, _ = run_cli(
                ["--workspace", str(workspace), "run", "--force",
                 "--fixtures", str(fixtures), "--out", str(out_dir), "--json"]
            )
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(out)["generated"])

    def test_show_help_does_not_onboard_existing_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "help-existing"
            workspace.mkdir(parents=True)
            code, _, _ = run_cli(["--workspace", str(workspace), "show", "help"])
            self.assertEqual(code, 0)
            self.assertFalse(entry.is_onboarded(workspace))
            code, out, _ = run_cli(
                ["--workspace", str(workspace), "run", "--fixtures",
                 str(support.make_fixtures(Path(tmp) / "fixtures")), "--json"]
            )
            data = json.loads(out)
            self.assertFalse(data["generated"])
            self.assertEqual(data["status"], "onboarding")

    def test_show_help_does_not_clear_awaiting_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "help-awaiting"
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            run_cli(["--workspace", str(workspace), "show", "help"])
            self.assertTrue(entry.needs_choice(workspace))
            code, out, _ = run_cli(["--workspace", str(workspace), "run", "--json"])
            data = json.loads(out)
            self.assertEqual(data["status"], "awaiting_choice")
            self.assertFalse(data["generated"])

    def test_awaiting_choice_json_has_must_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "must-stop"
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            code, out, _ = run_cli(["--workspace", str(workspace), "run", "--json"])
            data = json.loads(out)
            self.assertTrue(data.get("must_stop"))
            self.assertIn("run", data.get("forbidden", []))

    def test_show_help_is_canonical_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "help"
            code, out, _ = run_cli(["--workspace", str(workspace), "show", "help"])
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), entry.menu_text().strip())

    def test_menu_reference_is_canonical(self):
        expected = (ROOT / "references" / "menu.md").read_text(encoding="utf-8").strip()
        self.assertEqual(entry.menu_text().strip(), expected)
        self.assertIn("1｜今日日报 · 热榜 + 关注提醒\n\n2｜筛选内容", entry.menu_text())
        self.assertFalse((ROOT / "assets" / "menu.txt").exists())

    def test_mark_only_is_silent_and_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "mark-only"
            code, out, err = run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
            self.assertTrue(entry.is_onboarded(workspace))
            self.assertTrue(entry.needs_choice(workspace))
            self.assertFalse((workspace / ".news-summary" / "news.db").exists())

    def test_mark_only_blocks_run_until_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "mark-then-wait"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            code, _, err = run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            self.assertEqual(code, 0, err)
            code, out, err = run_cli(
                ["--workspace", str(workspace), "run", "--fixtures", str(fixtures),
                 "--out", str(out_dir), "--json"]
            )
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["status"], "awaiting_choice")
            self.assertFalse(data["generated"])
            self.assertFalse((out_dir / "信息总结.html").exists())

            code, _, err = run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            self.assertEqual(code, 0, err)
            self.assertFalse(entry.needs_choice(workspace))
            code, out, err = run_cli(
                ["--workspace", str(workspace), "run", "--fixtures", str(fixtures),
                 "--out", str(out_dir), "--json"]
            )
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertTrue(data["generated"])
            self.assertTrue((out_dir / "信息总结.html").exists())

    def test_dry_run_fresh_does_not_create_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "not-created"
            code, out, _ = run_cli(["--workspace", str(workspace), "run", "--dry-run", "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["status"], "onboarding")
            self.assertFalse(workspace.exists())

    def test_default_prompt_opens_menu(self):
        text = (ROOT / "agents" / "doubao.yaml").read_text(encoding="utf-8")
        self.assertIn("打开信息总结菜单", text)
        self.assertIn("references/menu.md", text)
        self.assertIn("保留空行", text)
        self.assertNotIn("生成今天的日报", text)


if __name__ == "__main__":
    unittest.main()
