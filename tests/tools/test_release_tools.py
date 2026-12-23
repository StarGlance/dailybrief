"""发布工具测试：build_manifest / pack / verify_release 的白名单、确定性与恶意 ZIP 防护。"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import build_manifest  # noqa: E402
import pack as pack_mod  # noqa: E402
import verify_release  # noqa: E402

FIXED_DATE = (2026, 1, 1, 0, 0, 0)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def make_skill(tmp_path: Path) -> Path:
    root = tmp_path / "skill"
    _write(root / "VERSION", "8.0.0\n")
    _write(root / "SKILL.md", "---\nname: dailybrief\n---\n# 每日社媒简报\n")
    _write(root / "scripts" / "cli.py", "#!/usr/bin/env python3\nprint('cli')\n")
    _write(root / "assets" / "template" / "style.css", "body{color:#000}\n")
    _write(root / "tests" / "run_tests.py", "print('tests')\n")
    _write(root / "requirements.lock", "click==8.2.1\n")
    _write(root / "requirements-dev.lock", "pytest==9.2.0\n")
    _write(root / "requirements-image.lock", "Pillow==10.4.0\n")
    build_manifest.build_manifest(root)
    return root


def make_zip(tmp_path: Path) -> Path:
    root = make_skill(tmp_path)
    out = tmp_path / "out" / "dailybrief-8.0.0.zip"
    pack_mod.pack(root, out)
    return out


def _entry_info(name: str, mode: int = stat.S_IFREG | 0o644, date=FIXED_DATE) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=date)
    info.external_attr = mode << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def _rewrite(zip_path: Path, extra_entries=(), mutate=None, append: bytes = b"", comment: bytes = b"") -> Path:
    """以原 zip 条目为底，叠加恶意条目/字段，写到一个新的 zip 文件。"""
    out = zip_path.with_name("crafted-" + zip_path.name)
    with zipfile.ZipFile(zip_path, "r") as src, zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info)
            new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            new_info.external_attr = info.external_attr
            new_info.compress_type = info.compress_type
            if mutate is not None:
                data = mutate(info.filename, data)
            dst.writestr(new_info, data)
        for info, data in extra_entries:
            dst.writestr(info, data)
        if comment:
            dst.comment = comment
    raw = out.read_bytes() + append
    out.write_bytes(raw)
    return out


def _flip_byte(raw: bytes, marker: bytes) -> bytes:
    """定位 marker 所在的本地文件头，翻转其压缩数据区一字节。"""
    index = raw.find(marker)
    assert index >= 0
    header = raw.rfind(b"PK\x03\x04", 0, index)
    assert header >= 0
    name_len = int.from_bytes(raw[header + 26:header + 28], "little")
    extra_len = int.from_bytes(raw[header + 28:header + 30], "little")
    csize = int.from_bytes(raw[header + 18:header + 22], "little")
    assert csize > 0
    pos = header + 30 + name_len + extra_len + csize // 2
    return raw[:pos] + bytes([raw[pos] ^ 0xFF]) + raw[pos + 1:]


def test_verify_encrypted_zip_runtime_error_is_structured(tmp_path, monkeypatch):
    archive = make_zip(tmp_path)

    def encrypted(self):
        raise RuntimeError("File is encrypted, password required")

    monkeypatch.setattr(zipfile.ZipFile, "testzip", encrypted)
    result = verify_release.verify(archive)
    assert result["ok"] is False
    assert any("压缩流损坏" in row and "encrypted" in row for row in result["errors"])


# ---------------- build_manifest ----------------

def test_manifest_lists_sorted_files_without_self(tmp_path):
    root = make_skill(tmp_path)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    paths = [row["path"] for row in manifest["files"]]
    assert paths == sorted(paths, key=lambda rel: (rel.lower(), rel))
    assert "manifest.json" not in paths and "VERSION" in paths and "scripts/cli.py" in paths
    assert manifest["version"] == "8.0.0" and manifest["schema_version"] == 1
    for row in manifest["files"]:
        assert len(row["sha256"]) == 64 and row["bytes"] == (root / row["path"]).stat().st_size


def _symlink_or_skip(source: Path, target: Path) -> None:
    try:
        os.symlink(source, target)
    except OSError as exc:
        pytest.skip("当前环境无法创建符号链接：%s" % exc)


def test_manifest_excludes_runtime_artifacts_and_rejects_symlink(tmp_path):
    root = make_skill(tmp_path)
    _write(root / "config.json", "{}")
    _write(root / "database" / "x.json", "{}")
    _write(root / "result" / "a.html", "<html>")
    _write(root / "logs" / "a.log", "log")
    _write(root / "__pycache__" / "x.txt", "c")
    manifest = build_manifest.build_manifest(root, write=False)
    paths = {row["path"] for row in manifest["files"]}
    for bad in ("config.json", "database/x.json", "result/a.html", "logs/a.log", "__pycache__/x.txt"):
        assert bad not in paths
    _symlink_or_skip(root / "VERSION", root / "VERSION.link")
    with pytest.raises(ValueError):
        build_manifest.collect_files(root)


def test_repo_only_files_excluded_from_manifest_and_pack(tmp_path):
    root = make_skill(tmp_path)
    _write(root / ".github" / "workflows" / "ci.yml", "name: CI\n")
    _write(root / ".gitignore", "config.json\n")
    _write(root / ".git" / "HEAD", "ref: refs/heads/main\n")
    manifest = build_manifest.build_manifest(root)
    paths = {row["path"] for row in manifest["files"]}
    assert ".gitignore" not in paths and not any(p.startswith(".github/") for p in paths)
    assert not any(p == ".git" or p.startswith(".git/") for p in paths)
    out = tmp_path / "dist" / "repo.zip"
    packed = pack_mod.pack(root, out)
    check = verify_release.verify(out, packed["sha256"], "v8.0.0")
    assert check["ok"] is True and check["errors"] == []
    with zipfile.ZipFile(out) as archive:
        names = archive.namelist()
    assert "dailybrief/.gitignore" not in names
    assert not any(name.startswith("dailybrief/.github/") for name in names)
    assert not any(name == "dailybrief/.git/HEAD" or name.startswith("dailybrief/.git/") for name in names)


# ---------------- pack + verify 正常路径 ----------------

def test_pack_roundtrip_is_deterministic_and_verifies(tmp_path):
    root = make_skill(tmp_path)
    out1 = tmp_path / "dist1" / "dailybrief-8.0.0.zip"
    out2 = tmp_path / "dist2" / "dailybrief-8.0.0.zip"
    r1 = pack_mod.pack(root, out1)
    r2 = pack_mod.pack(root, out2)
    assert out1.read_bytes() == out2.read_bytes()
    assert r1["sha256"] == r2["sha256"] and r1["ok"] is True
    result = verify_release.verify(out1, r1["sha256"], "v8.0.0")
    assert result["ok"] is True and result["errors"] == [] and result["version"] == "8.0.0"
    with zipfile.ZipFile(out1) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        assert names == sorted(names, key=lambda name: (name.lower(), name))
        assert all(name.startswith("dailybrief/") for name in names)
        assert all(info.date_time == FIXED_DATE for info in infos if not info.is_dir())
        modes = {info.filename: (info.external_attr >> 16) & 0o777 for info in infos if not info.is_dir()}
        assert modes["dailybrief/scripts/cli.py"] == 0o755
        assert modes["dailybrief/tests/run_tests.py"] == 0o755
        assert modes["dailybrief/SKILL.md"] == 0o644
        assert "dailybrief/manifest.json" in names and "dailybrief/VERSION" in names
        # 没有 manifest 之外的多余文件
        manifest = json.loads(archive.read("dailybrief/manifest.json"))
        assert len(manifest["files"]) + 1 == len([n for n in names if not n.endswith("/")])


def test_pack_rejects_output_inside_root(tmp_path):
    root = make_skill(tmp_path)
    with pytest.raises(ValueError):
        pack_mod.pack(root, root / "dailybrief.zip")


@pytest.mark.parametrize("kind", ["config", "database", "result", "cache", "log", "lock", "symlink", "venv"])
def test_pack_rejects_forbidden_content(tmp_path, kind):
    root = make_skill(tmp_path)
    if kind == "config":
        _write(root / "config.json", "{}")
    elif kind == "database":
        _write(root / "database" / "热榜" / "x.json", "{}")
    elif kind == "result":
        _write(root / "result" / "2026-06-10-第1期.html", "<html>")
    elif kind == "cache":
        _write(root / "__pycache__" / "x.pyc", "x")
    elif kind == "log":
        _write(root / "scripts" / "debug.log", "x")
    elif kind == "lock":
        _write(root / ".dailybrief.lock", "x")
    elif kind == "venv":
        _write(root / ".venv" / "pyvenv.cfg", "x")
    elif kind == "symlink":
        _symlink_or_skip(root / "VERSION", root / "link.txt")
    with pytest.raises(ValueError) as info:
        pack_mod.pack(root, tmp_path / "out.zip")
    assert "打包被拒绝" in str(info.value) or "拒绝打包" in str(info.value)
    assert not (tmp_path / "out.zip").exists()


def test_pack_rejects_stale_manifest(tmp_path):
    root = make_skill(tmp_path)
    _write(root / "SKILL.md", "changed after manifest\n")
    with pytest.raises(ValueError) as info:
        pack_mod.pack(root, tmp_path / "out.zip")
    assert "manifest" in str(info.value)
    assert not (tmp_path / "out.zip").exists()


def test_pack_cli_exit_codes(tmp_path):
    root = make_skill(tmp_path)
    out = tmp_path / "dist" / "pkg.zip"
    assert pack_mod.main(["--root", str(root), "--out", str(out), "--tag", "v8.0.0"]) == 0
    assert verify_release.main([str(out), "--tag", "v8.0.0"]) == 0
    assert verify_release.main([str(out), "--tag", "v9.0.0"]) == 1
    _write(root / "config.json", "{}")
    assert pack_mod.main(["--root", str(root), "--out", str(tmp_path / "dist" / "bad.zip")]) == 1
    assert verify_release.main([str(tmp_path / "missing.zip")]) == 1


# ---------------- verify_release 拒绝恶意 ZIP ----------------

@pytest.mark.parametrize(
    "bad_name",
    [
        "dailybrief/../evil.txt",
        "dailybrief/a/../../evil.txt",
        "dailybrief\\evil.txt",
        "dailybrief/C:/evil.txt",
        "dailybrief/./evil.txt",
        "dailybrief/a//evil.txt",
        "/dailybrief/abs.txt",
        "other/evil.txt",
        "dailybrief/\x00evil.txt",
    ],
)
def test_verify_rejects_malicious_paths(tmp_path, bad_name):
    good = make_zip(tmp_path)
    crafted = _rewrite(good, extra_entries=[(_entry_info(bad_name), b"evil")])
    result = verify_release.verify(crafted)
    assert result["ok"] is False and result["errors"]
    assert verify_release.main([str(crafted)]) == 1


def test_verify_rejects_duplicate_entries_and_duplicate_normalized(tmp_path):
    good = make_zip(tmp_path)
    dup = _rewrite(good, extra_entries=[(_entry_info("dailybrief/VERSION"), b"8.0.0\n")])
    result = verify_release.verify(dup)
    assert result["ok"] is False
    assert any("重复" in e for e in result["errors"])
    case_dup = _rewrite(good, extra_entries=[(_entry_info("dailybrief/version"), b"8.0.0\n")])
    result2 = verify_release.verify(case_dup)
    assert result2["ok"] is False and any("重复规范化路径" in e for e in result2["errors"])


def test_verify_rejects_symlink_entry(tmp_path):
    good = make_zip(tmp_path)
    crafted = _rewrite(good, extra_entries=[(_entry_info("dailybrief/link", stat.S_IFLNK | 0o777), b"/etc/passwd")])
    result = verify_release.verify(crafted)
    assert result["ok"] is False and any("符号链接" in e for e in result["errors"])


def test_verify_rejects_trailing_data_comment_and_bad_stream(tmp_path):
    good = make_zip(tmp_path)
    tail = good.with_name("tail.zip")
    tail.write_bytes(good.read_bytes() + b"TRAILING")
    result = verify_release.verify(tail)
    assert result["ok"] is False and any("EOCD" in e or "尾" in e for e in result["errors"])

    commented = _rewrite(good, comment=b"hello")
    result2 = verify_release.verify(commented)
    assert result2["ok"] is False and any("注释" in e for e in result2["errors"])

    raw = good.read_bytes()
    marker = b"dailybrief/SKILL.md"
    corrupted = good.with_name("corrupt.zip")
    corrupted.write_bytes(_flip_byte(raw, marker))
    result3 = verify_release.verify(corrupted)
    assert result3["ok"] is False


def test_verify_rejects_zip_bomb(tmp_path):
    good = make_zip(tmp_path)
    bomb_data = b"\x00" * (2 * 1024 * 1024)  # 2MB 零字节，压缩后极小，压缩比远超 200
    crafted = _rewrite(good, extra_entries=[(_entry_info("dailybrief/bomb.bin"), bomb_data)])
    result = verify_release.verify(crafted)
    assert result["ok"] is False
    assert any("压缩比" in e for e in result["errors"])


def test_verify_rejects_tampered_content_and_manifest(tmp_path):
    good = make_zip(tmp_path)
    tampered = _rewrite(good, mutate=lambda name, data: (data + b"#changed\n") if name == "dailybrief/SKILL.md" else data)
    result = verify_release.verify(tampered)
    assert result["ok"] is False and any("哈希不符" in e for e in result["errors"])

    missing_manifest = _rewrite(good, mutate=lambda name, data: data)  # 仅用于生成中间文件
    out = missing_manifest.with_name("no-manifest.zip")
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if info.filename == "dailybrief/manifest.json":
                continue
            dst.writestr(_entry_info(info.filename), src.read(info))
    result2 = verify_release.verify(out)
    assert result2["ok"] is False and any("manifest.json" in e for e in result2["errors"])

    extra = _rewrite(good, extra_entries=[(_entry_info("dailybrief/extra.txt"), b"hi")])
    result3 = verify_release.verify(extra)
    assert result3["ok"] is False and any("manifest 之外" in e for e in result3["errors"])


def test_verify_rejects_version_and_sha_mismatch(tmp_path):
    good = make_zip(tmp_path)
    result = verify_release.verify(good, expected_sha256="0" * 64)
    assert result["ok"] is False and any("sha256" in e for e in result["errors"])
    bad_version = _rewrite(good, mutate=lambda name, data: (b"9.9.9\n" if name == "dailybrief/VERSION" else data))
    result2 = verify_release.verify(bad_version)
    assert result2["ok"] is False and any("版本不一致" in e for e in result2["errors"])
    result3 = verify_release.verify(good, expected_tag="v7.0.1")
    assert result3["ok"] is False and any("tag" in e for e in result3["errors"])


def test_verify_rejects_forbidden_runtime_paths_in_zip(tmp_path):
    good = make_zip(tmp_path)
    for bad in ("dailybrief/config.json", "dailybrief/database/x.json", "dailybrief/result/a.html", "dailybrief/scripts/__pycache__/x.txt", "dailybrief/x.log"):
        crafted = _rewrite(good, extra_entries=[(_entry_info(bad), b"x")])
        result = verify_release.verify(crafted)
        assert result["ok"] is False, bad
        assert any("禁止" in e or "缓存" in e or "临时" in e for e in result["errors"]), (bad, result["errors"])


def test_tools_cli_runs_as_subprocess(tmp_path):
    root = make_skill(tmp_path)
    out = tmp_path / "dist" / "pkg.zip"
    proc = subprocess.run([sys.executable, str(TOOLS / "pack.py"), "--root", str(root), "--out", str(out)], capture_output=True, text=True)
    assert proc.returncode == 0 and "sha256" in proc.stdout and out.is_file()
    proc2 = subprocess.run([sys.executable, str(TOOLS / "verify_release.py"), str(out)], capture_output=True, text=True)
    assert proc2.returncode == 0 and json.loads(proc2.stdout)["ok"] is True
    manifest_proc = subprocess.run([sys.executable, str(TOOLS / "build_manifest.py"), "--root", str(root)], capture_output=True, text=True)
    assert manifest_proc.returncode == 0 and "manifest.json 已生成" in manifest_proc.stdout
