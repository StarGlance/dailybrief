from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import support  # noqa: E402
from support import run_cli  # noqa: E402
from contracts import validate_instance  # noqa: E402
from fetch import Fetcher  # noqa: E402
from models import ReportSpec  # noqa: E402
from sources import bilibili  # noqa: E402


class EndToEndTests(unittest.TestCase):
    def test_fixture_run_creates_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            code, _, err = run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            self.assertEqual(code, 0, err)
            self.assertEqual(
                run_cli(
                    ["--workspace", str(workspace), "edit", "person", "add",
                     "--platform", "bilibili", "--name", "示例UP主", "--uid", "1000001"]
                )[0],
                0,
            )
            self.assertEqual(
                run_cli(
                    ["--workspace", str(workspace), "edit", "person", "add",
                     "--platform", "rss", "--name", "示例 RSS", "--url", "https://example.com/feed"]
                )[0],
                0,
            )
            code, _, err = run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            self.assertEqual(code, 0, err)
            code, out, err = run_cli(
                ["--workspace", str(workspace), "run", "--fixtures", str(fixtures),
                 "--out", str(out_dir), "--json"]
            )
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertTrue(data["generated"])
            entry = out_dir / "信息总结.html"
            self.assertTrue(entry.exists())
            html = entry.read_text(encoding="utf-8")
            self.assertIn("热榜第一条", html)
            self.assertIn("示例UP主", html)
            self.assertIn("一篇关于离线阅读的文章", html)
            self.assertIn("badge-new", html)
            self.assertLess(len(html.encode("utf-8")), 5 * 1024 * 1024)
            self.assertTrue(any((out_dir / "归档").glob("信息总结-*.html")))

    def test_second_run_marks_no_new_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            args = ["--workspace", str(workspace), "run", "--fixtures", str(fixtures),
                    "--out", str(out_dir), "--json"]
            first = json.loads(run_cli(args)[1])
            second = json.loads(run_cli(args)[1])
            self.assertGreater(first["report"]["meta"]["new"], 0)
            self.assertEqual(second["report"]["meta"]["new"], 0)
            self.assertTrue(second["delivery"]["manifest"]["archive_skipped"])

    def test_source_result_contract_has_no_cursor_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            spec = ReportSpec(fixtures=str(support.make_fixtures(Path(tmp) / "fixtures")))
            config = {"people": [{"平台": "bilibili", "输入": "示例UP主", "id": "1000001", "分区": "关注"}]}
            result = bilibili.fetch(spec, config, Fetcher(workspace, spec))
            self.assertTrue(result.ok)
            data = result.to_dict()
            self.assertNotIn("cursor_keys", data)
            self.assertEqual(validate_instance(data, "contracts.schema.json", "SourceResult"), [])

    def test_archive_failure_does_not_block_entry(self):
        import deliver
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            real = deliver.atomic_write_text

            def flaky(path, text):
                if "归档" in str(path):
                    raise OSError("disk full")
                return real(path, text)

            with mock.patch.object(deliver, "atomic_write_text", flaky):
                deliver.deliver_html(
                    "<html>ok</html>",
                    workspace,
                    {"content": {"size_tier": "standard"}},
                    "2026-12-02",
                    out=str(out_dir),
                )
            self.assertTrue((out_dir / "信息总结.html").exists())

    def test_failed_source_returns_not_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            fixtures = workspace / "fixtures"
            fixtures.mkdir()
            (fixtures / "bilibili.ok.json").write_text(
                json.dumps({"ok": False, "error": "HTTP 412"}), encoding="utf-8"
            )
            spec = ReportSpec(fixtures=str(fixtures))
            config = {"people": [{"平台": "bilibili", "输入": "示例UP主", "id": "1000001", "分区": "关注"}]}
            result = bilibili.fetch(spec, config, Fetcher(workspace, spec))
            self.assertFalse(result.ok)
            self.assertEqual(result.items, [])

    def test_doctor_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            code, out, err = run_cli(["--workspace", str(workspace), "doctor", "--fix", "--json"])
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertTrue(data["ok"])

    def test_large_page_is_rejected(self):
        from deliver import DeliveryError, deliver_html

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(DeliveryError):
                deliver_html(
                    "x" * (5 * 1024 * 1024 + 1),
                    Path(tmp) / "ws",
                    {"content": {"size_tier": "hd"}},
                    "2026-12-02",
                    out=str(Path(tmp) / "out"),
                )

    def test_source_enable_disable_persists(self):
        # Regression: v6.0.0 crashed here because args.enable was never defined.
        # Also exercises --json at leaf-subcommand depth.
        from config import load_config

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            code, _, err = run_cli(
                ["--workspace", str(workspace), "edit", "source", "disable", "--name", "rss", "--json"]
            )
            self.assertEqual(code, 0, err)
            self.assertFalse(load_config(workspace)[0]["sources"]["rss"])
            code, _, err = run_cli(
                ["--workspace", str(workspace), "edit", "source", "enable", "--name", "rss", "--json"]
            )
            self.assertEqual(code, 0, err)
            self.assertTrue(load_config(workspace)[0]["sources"]["rss"])

    def test_run_persists_owner_identity(self):
        import sqlite3

        from paths import db_path

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            run_cli(["--workspace", str(workspace), "edit", "person", "add", "--platform", "bilibili",
                     "--name", "示例UP主", "--uid", "1000001"])
            run_cli(["--workspace", str(workspace), "edit", "person", "add", "--platform", "rss",
                     "--name", "示例 RSS", "--url", "https://example.com/feed"])
            code, out, err = run_cli(
                ["--workspace", str(workspace), "run", "--fixtures", str(fixtures),
                 "--out", str(out_dir), "--json"]
            )
            self.assertEqual(code, 0, err)
            connection = sqlite3.connect(str(db_path(workspace)))
            try:
                rows = connection.execute("SELECT source, owner_id FROM items").fetchall()
            finally:
                connection.close()
            owners = {}
            for source, owner in rows:
                owners.setdefault(source, set()).add(owner)
            self.assertEqual(owners["bilibili"], {"1000001"})
            self.assertEqual(owners["rss"], {"https://example.com/feed"})

    def test_removed_person_disappears_from_next_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out_dir = Path(tmp) / "out"
            fixtures = support.make_fixtures(Path(tmp) / "fixtures")
            run_cli(["--workspace", str(workspace), "entry", "--mark-only"])
            run_cli(["--workspace", str(workspace), "entry", "--choose", "1"])
            run_cli(["--workspace", str(workspace), "edit", "person", "add", "--platform", "bilibili",
                     "--name", "示例UP主", "--uid", "1000001"])
            run_cli(["--workspace", str(workspace), "edit", "person", "add", "--platform", "rss",
                     "--name", "示例 RSS", "--url", "https://example.com/feed"])
            args = ["--workspace", str(workspace), "run", "--fixtures", str(fixtures),
                    "--out", str(out_dir), "--json"]
            self.assertEqual(run_cli(args)[0], 0)
            first = (out_dir / "信息总结.html").read_text(encoding="utf-8")
            self.assertIn("示例UP主", first)
            code, _, err = run_cli(["--workspace", str(workspace), "edit", "person", "rm", "--uid", "1000001"])
            self.assertEqual(code, 0, err)
            self.assertEqual(run_cli(args)[0], 0)
            second = (out_dir / "信息总结.html").read_text(encoding="utf-8")
            self.assertNotIn("示例UP主", second)
            self.assertIn("示例 RSS", second)


if __name__ == "__main__":
    unittest.main()
