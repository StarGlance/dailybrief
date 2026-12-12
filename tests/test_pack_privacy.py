from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "tools" / "pack.py"


def build_tree(tmp: Path) -> Path:
    root = tmp / "skill"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "cli.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "VERSION").write_text("9.9.9", encoding="utf-8")
    (root / "result").mkdir()
    (root / "result" / ".gitkeep").write_text("", encoding="utf-8")
    return root


def run_pack(root: Path, target: Path):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(PACK), "--root", str(root), str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def names_in(target: Path):
    with zipfile.ZipFile(target) as archive:
        return archive.namelist()


class PackPrivacyTests(unittest.TestCase):
    def test_settings_file_blocks_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            target = Path(tmp) / "out.zip"
            (root / "设置.json").write_text("{}", encoding="utf-8")
            proc = run_pack(root, target)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertFalse(target.exists())
            self.assertIn("设置.json", proc.stderr)
            self.assertIn("未生成 zip", proc.stderr)

    def test_runtime_state_blocks_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            target = Path(tmp) / "out.zip"
            state = root / ".news-summary"
            state.mkdir()
            (state / "news.db").write_text("sqlite", encoding="utf-8")
            (root / "logs").mkdir()
            (root / "logs" / "delivery.log").write_text("x", encoding="utf-8")
            (root / ".env").write_text("TOKEN=1", encoding="utf-8")
            proc = run_pack(root, target)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertFalse(target.exists())
            for expected in (".news-summary", "logs", ".env"):
                self.assertIn(expected, proc.stderr)

    def test_result_artifacts_block_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            target = Path(tmp) / "out.zip"
            (root / "result" / "信息总结.html").write_text("<html></html>", encoding="utf-8")
            proc = run_pack(root, target)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("result/", proc.stderr)

    def test_clean_tree_packs_and_keeps_env_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            target = Path(tmp) / "out.zip"
            (root / ".env.example").write_text("TOKEN=", encoding="utf-8")
            (root / "_scratch").mkdir()
            (root / "_scratch" / "设置.json").write_text("{}", encoding="utf-8")
            proc = run_pack(root, target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(target.exists())
            names = names_in(target)
            self.assertIn("news-summary/scripts/cli.py", names)
            self.assertIn("news-summary/result/.gitkeep", names)
            self.assertIn("news-summary/.env.example", names)
            self.assertFalse([name for name in names if "_scratch" in name])

    def test_missing_skill_root_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty"
            empty.mkdir()
            proc = run_pack(empty, Path(tmp) / "out.zip")
            self.assertEqual(proc.returncode, 2)
            self.assertFalse((Path(tmp) / "out.zip").exists())

    def test_symlinked_file_blocks_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            target = Path(tmp) / "out.zip"
            secret = Path(tmp) / "secret.txt"
            secret.write_text("token", encoding="utf-8")
            try:
                (root / "scripts" / "linked.py").symlink_to(secret)
            except (OSError, NotImplementedError):
                self.skipTest("当前环境不允许创建符号链接")
            proc = run_pack(root, target)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertFalse(target.exists())
            self.assertIn("符号链接", proc.stderr)
            self.assertIn("scripts/linked.py", proc.stderr)

    def test_symlink_scan_logic_marks_links(self):
        # Windows may forbid creating links; still exercise the scan branch.
        from unittest import mock

        sys.path.insert(0, str(ROOT / "tools"))
        import pack

        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            linked = root / "scripts" / "cli.py"
            real = Path.is_symlink
            with mock.patch.object(
                Path, "is_symlink", lambda self: True if self == linked else real(self)
            ):
                hits = pack.scan_forbidden(root)
            self.assertTrue(any("符号链接" in hit for hit in hits), hits)
            self.assertTrue(any("scripts/cli.py" in hit for hit in hits), hits)

    def test_symlinked_directory_blocks_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            target = Path(tmp) / "out.zip"
            outside = Path(tmp) / "outside"
            outside.mkdir()
            (outside / "leak.txt").write_text("secret", encoding="utf-8")
            try:
                (root / "linked").symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("当前环境不允许创建符号链接")
            proc = run_pack(root, target)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertFalse(target.exists())
            self.assertIn("符号链接", proc.stderr)
            self.assertIn("linked", proc.stderr)

    def test_underscore_symlink_is_still_refused(self):
        from unittest import mock

        sys.path.insert(0, str(ROOT / "tools"))
        import pack

        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            hidden = root / "_linked.py"
            hidden.write_text("x", encoding="utf-8")
            real = Path.is_symlink
            with mock.patch.object(
                Path, "is_symlink", lambda self: True if self == hidden else real(self)
            ):
                hits = pack.scan_forbidden(root)
            self.assertTrue(any("_linked.py" in hit for hit in hits), hits)

    @unittest.skipUnless(os.name == "nt", "junction 只在 Windows 上存在")
    def test_junction_blocks_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_tree(Path(tmp))
            target = Path(tmp) / "out.zip"
            outside = Path(tmp) / "outside"
            outside.mkdir()
            (outside / "leak.txt").write_text("secret", encoding="utf-8")
            link = root / "junction"
            made = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                capture_output=True,
                text=True,
            )
            if made.returncode != 0:
                self.skipTest("当前环境不允许创建 junction")
            try:
                proc = run_pack(root, target)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertFalse(target.exists())
                self.assertIn("重解析点", proc.stderr)
                self.assertIn("junction", proc.stderr)
            finally:
                # Remove the junction itself before TemporaryDirectory cleanup:
                # a dangling junction makes rmtree fail with WinError 5.
                try:
                    link.rmdir()
                except OSError:
                    pass
            self.assertFalse(
                os.path.lexists(str(link)), "junction 未被清理，临时目录清理会再次失败"
            )


if __name__ == "__main__":
    unittest.main()
