from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import doctor  # noqa: E402
from paths import ensure_dirs, output_root  # noqa: E402

CONFIG = {"content": {"archive_days": 90, "retention_days": 180}}


def old_archive(folder: Path) -> Path:
    path = folder / "归档" / "信息总结-2020-01-01.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("old", encoding="utf-8")
    return path


class CleanupRootsTests(unittest.TestCase):
    def test_cleanup_with_out_outside_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out = Path(tmp) / "out"
            ensure_dirs(workspace, str(out))
            archive = old_archive(out)
            dry = doctor.cleanup(workspace, config=CONFIG, dry_run=True, out=str(out))
            self.assertEqual(dry["archives"], 1)
            self.assertTrue(archive.exists())
            done = doctor.cleanup(workspace, config=CONFIG, dry_run=False, out=str(out))
            self.assertEqual(done["archives"], 1)
            self.assertFalse(archive.exists())

    def test_cleanup_with_env_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            out = Path(tmp) / "envout"
            ensure_dirs(workspace, str(out))
            archive = old_archive(out)
            with mock.patch.dict(os.environ, {"NEWS_SUMMARY_OUTPUT": str(out)}):
                done = doctor.cleanup(workspace, config=CONFIG, dry_run=False)
            self.assertEqual(done["archives"], 1)
            self.assertFalse(archive.exists())

    def test_default_output_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            skill = Path(tmp) / "skill"
            with mock.patch("paths.SKILL_ROOT", skill):
                ensure_dirs(workspace)
                archive = old_archive(output_root(workspace))
                done = doctor.cleanup(workspace, config=CONFIG, dry_run=False)
            self.assertEqual(done["archives"], 1)
            self.assertFalse(archive.exists())

    def test_traversal_is_still_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"
            ensure_dirs(workspace)
            outside = Path(tmp) / "outside.html"
            outside.write_text("x", encoding="utf-8")
            self.assertEqual(doctor._safe_delete(outside, [workspace], dry_run=False), 0)
            self.assertTrue(outside.exists())


if __name__ == "__main__":
    unittest.main()
