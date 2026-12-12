from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from paths import (  # noqa: E402
    SKILL_ROOT,
    archive_path,
    ensure_dirs,
    entry_path,
    output_root,
)


class OutputPathTests(unittest.TestCase):
    def test_default_root_is_skill_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            self.assertEqual(output_root(workspace), SKILL_ROOT / "result")
            self.assertEqual(entry_path(workspace), SKILL_ROOT / "result" / "信息总结.html")
            self.assertEqual(
                archive_path(workspace, "2026-12-12"),
                SKILL_ROOT / "result" / "归档" / "信息总结-2026-12-12.html",
            )

    def test_out_flag_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            target = Path(tmp) / "custom"
            self.assertEqual(output_root(workspace, str(target)), target.resolve())
            self.assertEqual(entry_path(workspace, str(target)).parent, target.resolve())

    def test_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            target = Path(tmp) / "envout"
            with mock.patch.dict(os.environ, {"NEWS_SUMMARY_OUTPUT": str(target)}):
                self.assertEqual(output_root(workspace), target.resolve())

    def test_fallback_when_skill_not_writable(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            with mock.patch("paths._can_write_dir", return_value=False):
                with mock.patch("paths.SKILL_ROOT", Path(tmp) / "readonly-skill"):
                    self.assertEqual(output_root(workspace), workspace / "result")

    def test_ensure_dirs_creates_archive_under_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            target = Path(tmp) / "out"
            ensure_dirs(workspace, str(target))
            self.assertTrue((target / "归档").is_dir())
            self.assertTrue((workspace / ".news-summary").is_dir())
            self.assertFalse((workspace / "归档").exists())


if __name__ == "__main__":
    unittest.main()
