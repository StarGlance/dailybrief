#!/usr/bin/env python3
"""生成 manifest.json：列出发布包内全部文件的相对路径、sha256 与字节数。

规则：
- 路径用 POSIX `/` 分隔，排序键为 (小写路径, 原路径)，UTF-8、LF、ensure_ascii=False。
- 排除运行时与开发期产物：config.json、database/、result/、staging/、__pycache__/、
  .pytest_cache/、*.pyc、*.log、*.tmp、*.swp、.dailybrief.lock、.DS_Store、.git/、符号链接。
- manifest.json 自身不列入 files。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.dont_write_bytecode = True
from pathlib import Path
from typing import Any, Dict, List

TOOL_VERSION = "1.0"
EXCLUDED_TOP_DIRS = {"database", "result", "staging", ".git", ".github", ".pytest_cache", "dist", "build"}
EXCLUDED_DIR_NAMES = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
EXCLUDED_FILES = {"config.json", "manifest.json", ".dailybrief.lock", ".gitignore", ".DS_Store"}
EXCLUDED_SUFFIXES = (".pyc", ".pyo", ".log", ".tmp", ".swp", ".swo", ".bak", "~")


def _skip_dir(rel_parts: tuple, name: str) -> bool:
    if name in EXCLUDED_DIR_NAMES or name.endswith(".egg-info"):
        return True
    if len(rel_parts) == 0 and name in EXCLUDED_TOP_DIRS:
        return True
    return False


def _skip_file(rel_parts: tuple, name: str) -> bool:
    if name in EXCLUDED_FILES:
        return True
    if name.startswith(".#") or name.endswith(EXCLUDED_SUFFIXES):
        return True
    if name == ".DS_Store":
        return True
    return False


def collect_files(root: Path) -> List[str]:
    """返回应进入 manifest 的相对路径（已排序）。符号链接一律拒绝进入。"""
    root = Path(root).resolve()
    found: List[str] = []
    for current, dirs, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        rel_dir = current_path.relative_to(root)
        rel_parts = rel_dir.parts
        kept_dirs = []
        for name in sorted(dirs):
            full = current_path / name
            if full.is_symlink():
                raise ValueError("拒绝打包符号链接目录：%s" % full.relative_to(root).as_posix())
            if _skip_dir(rel_parts, name):
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in sorted(files):
            full = current_path / name
            if full.is_symlink():
                raise ValueError("拒绝打包符号链接文件：%s" % full.relative_to(root).as_posix())
            if _skip_file(rel_parts, name):
                continue
            rel = (rel_dir / name).as_posix()
            if rel.startswith("./"):
                rel = rel[2:]
            found.append(rel)
    found.sort(key=lambda rel: (rel.lower(), rel))
    return found


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_version(root: Path) -> str:
    version = (Path(root) / "VERSION").read_text(encoding="utf-8").strip()
    if not version:
        raise ValueError("VERSION 为空")
    return version


def build_manifest(root: Path, *, write: bool = True) -> Dict[str, Any]:
    root = Path(root).resolve()
    files = []
    for rel in collect_files(root):
        path = root / rel
        files.append({"path": rel, "sha256": _sha256(path), "bytes": path.stat().st_size})
    manifest = {
        "schema_version": 1,
        "name": "dailybrief",
        "version": read_version(root),
        "files": files,
    }
    if write:
        target = root / "manifest.json"
        text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, target)
    return manifest


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 DailyBrief 发布 manifest.json")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="skill 根目录（默认本脚本上级）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        manifest = build_manifest(root)
    except (OSError, ValueError) as exc:
        print("生成失败：%s" % exc, file=sys.stderr)
        return 1
    total = sum(row["bytes"] for row in manifest["files"])
    print("manifest.json 已生成：%d 个文件，%.1f KB，version=%s" % (len(manifest["files"]), total / 1024.0, manifest["version"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())