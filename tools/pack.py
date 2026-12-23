#!/usr/bin/env python3
"""把 skill 根目录打成可发布的 zip（顶层目录固定为 dailybrief/）。

- 只读根目录打包；不修改源码（manifest 必须已是最新，否则拒绝）。
- 拒绝：config.json、database/、result/、staging/、__pycache__/、.pytest_cache/、
  临时/日志文件、符号链接、嵌套 .git。
- 确定性：条目按路径排序、固定时间戳（2026-01-01 00:00:00）、固定权限 0644/0755、ZIP_DEFLATED。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys

sys.dont_write_bytecode = True
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_manifest  # noqa: E402

TOP_PREFIX = "dailybrief/"
FIXED_DATE = (2026, 1, 1, 0, 0, 0)
FORBIDDEN_TOP = {"config.json", "database", "result", "staging", "dist", ".git", ".pytest_cache", ".venv", "venv"}
FORBIDDEN_ANY = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv"}
FORBIDDEN_NAMES = {".dailybrief.lock", ".DS_Store", "config.json"}
FORBIDDEN_SUFFIXES = (".pyc", ".pyo", ".log", ".tmp", ".swp", ".swo", ".bak", "~")
# 仓库专用路径：仅存在于 GitHub 仓库根目录，不进入 manifest 与发布 zip（嵌套 .git 仍拒绝）
REPO_ONLY_PATHS = {".github", ".gitignore", ".git"}


def _forbidden_reason(rel: str) -> str:
    parts = rel.split("/")
    name = parts[-1]
    if parts[0] in FORBIDDEN_TOP:
        return "禁止打包路径：%s" % rel
    if any(part in FORBIDDEN_ANY for part in parts):
        return "禁止打包缓存/仓库目录：%s" % rel
    if name in FORBIDDEN_NAMES:
        return "禁止打包运行时文件：%s" % rel
    if name.startswith(".#") or name.endswith(FORBIDDEN_SUFFIXES):
        return "禁止打包临时/日志文件：%s" % rel
    if rel.startswith("../") or rel.startswith("/") or "\\" in rel or "\x00" in rel or (len(rel) > 1 and rel[1] == ":"):
        return "非法路径：%s" % rel
    return ""


def _scan(root: Path) -> Tuple[List[str], List[str], List[str]]:
    files: List[str] = []
    dirs: List[str] = []
    problems: List[str] = []
    for current, subdirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        rel_dir = current_path.relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        kept = []
        for name in sorted(subdirs):
            full = current_path / name
            rel = name if not rel_dir else rel_dir + "/" + name
            if rel in REPO_ONLY_PATHS:
                continue
            if full.is_symlink():
                problems.append("拒绝符号链接目录：%s" % rel)
                continue
            reason = _forbidden_reason(rel)
            if reason:
                problems.append(reason)
                continue
            kept.append(name)
            dirs.append(rel)
        subdirs[:] = kept
        for name in sorted(names):
            full = current_path / name
            rel = name if not rel_dir else rel_dir + "/" + name
            if rel in REPO_ONLY_PATHS:
                continue
            if full.is_symlink():
                problems.append("拒绝符号链接文件：%s" % rel)
                continue
            reason = _forbidden_reason(rel)
            if reason:
                problems.append(reason)
                continue
            if not full.is_file():
                problems.append("拒绝非常规文件：%s" % rel)
                continue
            files.append(rel)
    files.sort(key=lambda rel: (rel.lower(), rel))
    dirs.sort(key=lambda rel: (rel.lower(), rel))
    return files, dirs, problems


def _manifest_consistent(root: Path, files: List[str]) -> List[str]:
    problems: List[str] = []
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return ["manifest.json 缺失：请先运行 python3 tools/build_manifest.py"]
    try:
        stored = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return ["manifest.json 无法解析：%s" % exc]
    fresh = build_manifest.build_manifest(root, write=False)
    if stored.get("version") != fresh.get("version"):
        problems.append("manifest 版本与 VERSION 不一致（%s != %s）" % (stored.get("version"), fresh.get("version")))
    stored_rows = {row.get("path"): row for row in stored.get("files") or []}
    fresh_rows = {row["path"]: row for row in fresh["files"]}
    only_stored = sorted(set(stored_rows) - set(fresh_rows))
    only_fresh = sorted(set(fresh_rows) - set(stored_rows))
    if only_stored:
        problems.append("manifest 列出了不存在的文件：%s" % "、".join(only_stored[:5]))
    if only_fresh:
        problems.append("manifest 缺少文件：%s" % "、".join(only_fresh[:5]))
    for rel, row in fresh_rows.items():
        have = stored_rows.get(rel)
        if have and (have.get("sha256") != row["sha256"] or have.get("bytes") != row["bytes"]):
            problems.append("manifest 哈希过期：%s" % rel)
    if [row.get("path") for row in stored.get("files") or []] != [row["path"] for row in fresh["files"]]:
        problems.append("manifest 文件顺序不是规范排序")
    return problems


def _file_mode(rel: str, source: Path) -> int:
    if rel in ("scripts/cli.py", "tests/run_tests.py") or rel.startswith("tools/"):
        return 0o755
    if source.suffix == ".py":
        return 0o644
    return 0o644


def pack(root: Path, out_path: Path) -> Dict[str, Any]:
    root = Path(root).resolve()
    out_path = Path(out_path).resolve()
    if root == out_path or root in out_path.parents:
        raise ValueError("输出 zip 不能放在 skill 根目录内：%s" % out_path)
    files, dirs, problems = _scan(root)
    problems.extend(_manifest_consistent(root, files))
    if problems:
        raise ValueError("打包被拒绝：\n  - " + "\n  - ".join(problems[:20]))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(out_path.name + ".tmp")
    entries: List[str] = []
    all_files = [rel for rel in files if rel != "manifest.json"] + ["manifest.json"]
    plan: List[Tuple[str, str, bool]] = [(rel_dir + "/", "dir", True) for rel_dir in dirs]
    plan += [(rel, "file", False) for rel in all_files]
    plan.sort(key=lambda item: (item[0].lower(), item[0]))
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for rel, kind, is_dir in plan:
            entry = TOP_PREFIX + rel
            if is_dir:
                info = zipfile.ZipInfo(entry, date_time=FIXED_DATE)
                info.external_attr = (stat.S_IFDIR | 0o755) << 16 | 0x10
                info.compress_type = zipfile.ZIP_STORED
                archive.writestr(info, b"")
            else:
                source = root / rel
                data = source.read_bytes()
                info = zipfile.ZipInfo(entry, date_time=FIXED_DATE)
                mode = _file_mode(rel, source)
                info.external_attr = (stat.S_IFREG | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data)
            entries.append(entry)
    os.replace(tmp_path, out_path)
    digest = hashlib.sha256(out_path.read_bytes()).hexdigest()
    return {"ok": True, "zip": str(out_path), "bytes": out_path.stat().st_size, "sha256": digest, "files": len(all_files), "entries": len(entries), "version": build_manifest.read_version(root)}


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把 DailyBrief skill 根目录打成发布 zip")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="skill 根目录")
    parser.add_argument("--out", default=None, help="输出 zip 路径（默认根目录旁边的 dailybrief-<version>.zip）")
    parser.add_argument("--tag", default="", help="可选：期望的发布 tag（如 v8.0.0），须与 VERSION 一致")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        version = build_manifest.read_version(root)
        if args.tag and args.tag.lstrip("v") != version:
            raise ValueError("tag 与 VERSION 不一致：tag=%s VERSION=%s" % (args.tag, version))
        out = Path(args.out) if args.out else root.parent / ("dailybrief-%s.zip" % version)
        result = pack(root, out)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("已打包：%s（%d 个文件，%.1f KB）" % (result["zip"], result["files"], result["bytes"] / 1024.0))
    print("sha256：%s" % result["sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())