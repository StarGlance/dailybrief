from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFY = ROOT / "tools" / "verify_release.py"


def make_release(tmp: Path, version: str = "1.2.3"):
    root = tmp / "skill"
    (root / "scripts").mkdir(parents=True)
    cli = root / "scripts" / "cli.py"
    cli.write_text("print('ok')\n", encoding="utf-8")
    (root / "VERSION").write_text(version, encoding="utf-8")
    files = [
        {
            "path": "scripts/cli.py",
            "sha256": hashlib.sha256(cli.read_bytes()).hexdigest(),
            "bytes": cli.stat().st_size,
        }
    ]
    manifest = {"version": version, "file_count": len(files), "files": files}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    zip_path = tmp / "release.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.write(cli, "news-summary/scripts/cli.py")
        archive.write(root / "VERSION", "news-summary/VERSION")
    return root, zip_path


def run_verify(root: Path, tag: str = "", zip_path: Path | None = None):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    args = [sys.executable, str(VERIFY), "--root", str(root)]
    if tag:
        args += ["--tag", tag]
    if zip_path is not None:
        args += ["--zip", str(zip_path)]
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env
    )


class ReleaseVerifyTests(unittest.TestCase):
    def test_matching_release_passes_with_and_without_v(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            for tag in ("v1.2.3", "1.2.3"):
                proc = run_verify(root, tag, zip_path)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn("校验通过", proc.stdout)

    def test_tag_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            proc = run_verify(root, "v1.2.4", zip_path)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("不一致", proc.stdout)

    def test_manifest_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            (root / "scripts" / "cli.py").write_text("print('tampered')\n", encoding="utf-8")
            proc = run_verify(root, "v1.2.3", zip_path)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("SHA-256 不匹配", proc.stdout)

    def test_file_count_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            manifest["file_count"] = 99
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            proc = run_verify(root, "v1.2.3", zip_path)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("file_count", proc.stdout)

    def test_zip_with_private_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            with zipfile.ZipFile(zip_path, "a") as archive:
                archive.writestr("news-summary/设置.json", "{}")
            proc = run_verify(root, "v1.2.3", zip_path)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("禁止文件", proc.stdout)

    def test_zip_missing_manifest_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            thin = Path(tmp) / "thin.zip"
            with zipfile.ZipFile(thin, "w") as archive:
                archive.write(root / "VERSION", "news-summary/VERSION")
            proc = run_verify(root, "v1.2.3", thin)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("zip 缺少 manifest 文件", proc.stdout)

    def test_zip_content_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = make_release(Path(tmp))
            tampered = Path(tmp) / "tampered.zip"
            with zipfile.ZipFile(tampered, "w") as archive:
                archive.writestr("news-summary/scripts/cli.py", "print('tampered')\n")
                archive.writestr("news-summary/VERSION", "1.2.3")
            proc = run_verify(root, "v1.2.3", tampered)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("zip 内容哈希不匹配：scripts/cli.py", proc.stdout)

    def test_zip_extra_file_outside_manifest_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            with zipfile.ZipFile(zip_path, "a") as archive:
                archive.writestr("news-summary/scripts/evil.py", "print('x')\n")
            proc = run_verify(root, "v1.2.3", zip_path)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("zip 含清单外文件：news-summary/scripts/evil.py", proc.stdout)

    def test_zip_release_files_outside_manifest_are_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zip_path = make_release(Path(tmp))
            with zipfile.ZipFile(zip_path, "a") as archive:
                archive.writestr("news-summary/README.md", "# doc\n")
                archive.writestr("news-summary/tests/test_x.py", "pass\n")
                archive.writestr("news-summary/.github/workflows/test.yml", "name: t\n")
            proc = run_verify(root, "v1.2.3", zip_path)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
