#!/usr/bin/env python3
"""Build the release zip from manifest.json (whitelist) plus a reject scan.

Production files listed in manifest.json (hash-verified), manifest.json itself,
and the ordinary files under tests/, tools/ and docs/ enter the package.
Before anything is written, the skill tree is scanned for private or runtime
leftovers; any hit aborts with exit code 2 and no zip.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Importing verify_release must not leave tools/__pycache__ behind: the next
# pack run would rightly treat that as a leftover and refuse to build.
sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_PREFIX = "dailybrief/"
EXTRA_PREFIXES = ("tests/", "tools/", "docs/")
FIXED_DATE = (1980, 1, 1, 0, 0, 0)
RUNTIME_DIRS = ("database", "result")
SKIP_DIRS = ("dist",)
JUNK_FILES = (".DS_Store", "Thumbs.db", "desktop.ini")


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _is_link(path: Path) -> bool:
    """Symlink or any Windows reparse point (junction) may point outside."""
    try:
        if path.is_symlink():
            return True
        info = path.lstat()
    except OSError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def forbidden_reason(rel: str) -> str:
    """Why a relative package path must never ship, or "" when it is fine."""
    parts = rel.split("/")
    name = parts[-1]
    if name == "config.json":
        return "用户订阅配置"
    if parts[0] in RUNTIME_DIRS:
        return "运行期数据目录"
    for part in parts:
        if part == "__pycache__":
            return "Python 缓存目录"
        if part == ".git":
            return "git 元数据"
        if part.startswith(".tmp-"):
            return "临时目录"
    if name.lower().endswith(".log"):
        return "日志文件"
    if name in JUNK_FILES:
        return "系统垃圾文件"
    return ""


def _scan_runtime(root: Path, runtime: str, hits: List[str]) -> None:
    folder = root / runtime
    if not folder.exists():
        return
    if _is_link(folder):
        hits.append("%s（符号链接或重解析点）" % runtime)
        return
    for current, dirnames, filenames in os.walk(str(folder), followlinks=False):
        base = Path(current)
        for name in sorted(dirnames):
            child = base / name
            if _is_link(child):
                hits.append("%s（符号链接或重解析点）" % _rel(child, root))
        for name in sorted(filenames):
            child = base / name
            if _is_link(child):
                hits.append("%s（符号链接或重解析点）" % _rel(child, root))
            else:
                hits.append("%s（%s 内含运行期文件）" % (_rel(child, root), runtime))


def reject_scan(root: Path) -> List[str]:
    """Every private/runtime file or link in the tree, before zipping."""
    hits: List[str] = []
    config = root / "config.json"
    if config.exists() or _is_link(config):
        hits.append("config.json（用户订阅配置）")
    for runtime in RUNTIME_DIRS:
        _scan_runtime(root, runtime, hits)
    for current, dirnames, filenames in os.walk(str(root), followlinks=False):
        base = Path(current)
        kept: List[str] = []
        for name in sorted(dirnames):
            child = base / name
            rel = _rel(child, root)
            if _is_link(child):
                hits.append("%s（符号链接或重解析点）" % rel)
                continue
            top = rel.split("/", 1)[0]
            if top in RUNTIME_DIRS or top in SKIP_DIRS or rel == ".git":
                continue
            if name in ("__pycache__", ".git") or name.startswith(".tmp-"):
                hits.append("%s（%s）" % (rel, forbidden_reason(rel) or "临时目录"))
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            child = base / name
            rel = _rel(child, root)
            if _is_link(child):
                hits.append("%s（符号链接或重解析点）" % rel)
                continue
            if rel in ("config.json", ".git"):
                continue
            reason = forbidden_reason(rel)
            if reason and reason not in ("用户订阅配置", "运行期数据目录"):
                hits.append("%s（%s）" % (rel, reason))
    return hits


def _manifest_path_problems(files: List[Any]) -> List[str]:
    problems: List[str] = []
    for entry in files:
        rel = str((entry or {}).get("path") or "") if isinstance(entry, dict) else ""
        parts = rel.split("/")
        if not rel or rel.startswith("/") or "\\" in rel or ".." in parts or ":" in parts[0]:
            problems.append("manifest 条目路径不合法：%r" % rel)
            continue
        reason = forbidden_reason(rel)
        if reason:
            problems.append("manifest 条目禁止入包：%s（%s）" % (rel, reason))
    return problems


def _manifest_file_problems(root: Path, files: List[Any]) -> List[str]:
    problems: List[str] = []
    for entry in files:
        if not isinstance(entry, dict):
            problems.append("manifest 条目不是对象")
            continue
        rel = str(entry.get("path") or "")
        target = root / rel
        if not target.is_file() or _is_link(target):
            problems.append("%s（缺失或不是普通文件）" % rel)
            continue
        data = target.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            problems.append("%s（sha256 与 manifest 不符）" % rel)
        if isinstance(entry.get("bytes"), int) and entry["bytes"] != len(data):
            problems.append("%s（字节数与 manifest 不符）" % rel)
    return problems


def _extra_files(root: Path) -> List[Tuple[str, Path]]:
    """Ordinary files under tests/, tools/ and docs/, sorted by relative path."""
    found: List[Tuple[str, Path]] = []
    for prefix in EXTRA_PREFIXES:
        top = root / prefix.rstrip("/")
        if not top.is_dir() or _is_link(top):
            continue
        for current, dirnames, filenames in os.walk(str(top), followlinks=False):
            base = Path(current)
            kept: List[str] = []
            for name in sorted(dirnames):
                child = base / name
                if _is_link(child) or name == "__pycache__" or name.startswith(".tmp-"):
                    continue
                kept.append(name)
            dirnames[:] = kept
            for name in sorted(filenames):
                child = base / name
                rel = _rel(child, root)
                if _is_link(child) or not child.is_file():
                    continue
                if "__pycache__" in rel.split("/") or any(part.startswith(".tmp-") for part in rel.split("/")):
                    continue
                found.append((rel, child))
    return sorted(found, key=lambda row: row[0])


def _zip_info(arcname: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(arcname, date_time=FIXED_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    info.create_system = 3
    return info


def write_zip(
    target: Path,
    root: Path,
    files: List[Dict[str, Any]],
    manifest_bytes: bytes,
    extras: Optional[List[Tuple[str, Path]]] = None,
) -> Dict[str, int]:
    """Write a deterministic zip: manifest files, extras, then manifest.json."""
    count = 0
    extra_count = 0
    with zipfile.ZipFile(str(target), "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for entry in sorted(files, key=lambda row: str(row.get("path"))):
            rel = str(entry["path"])
            archive.writestr(_zip_info(PACKAGE_PREFIX + rel), (root / rel).read_bytes(), compresslevel=9)
            count += 1
        for rel, path in sorted(extras or [], key=lambda row: row[0]):
            archive.writestr(_zip_info(PACKAGE_PREFIX + rel), path.read_bytes(), compresslevel=9)
            extra_count += 1
        archive.writestr(_zip_info(PACKAGE_PREFIX + "manifest.json"), manifest_bytes, compresslevel=9)
    return {"manifest": count, "extra": extra_count}


def _verify_module():
    # Imported lazily: verify_release imports forbidden_reason from this module.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import verify_release

    return verify_release


def _load_manifest(root: Path) -> Tuple[Optional[str], List[Dict[str, Any]], bytes]:
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    manifest_path = root / "manifest.json"
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw.decode("utf-8"))
    if str(manifest.get("version") or "") != version:
        return None, [], raw
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        return None, [], raw
    return version, files, raw


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="按 manifest 白名单打包发布 zip")
    parser.add_argument("--out", default="", help="输出 zip 路径（默认 dist/dailybrief-<VERSION>.zip）")
    parser.add_argument("--tag", default="", help="发布 tag，例如 v7.0.0-beta.2（会交给 verify_release 校验）")
    parser.add_argument("--root", default=str(SKILL_ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    root = Path(args.root).expanduser().resolve()
    if not (root / "scripts" / "cli.py").is_file():
        print("拒绝打包：%s 不是 skill 根目录" % root, file=sys.stderr)
        return 2
    try:
        version, files, manifest_bytes = _load_manifest(root)
    except (OSError, ValueError) as exc:
        print("拒绝打包：VERSION 或 manifest.json 无法读取（%s）" % exc, file=sys.stderr)
        return 2
    if version is None:
        print("拒绝打包：manifest.json 的 version/files 与 VERSION 不一致或为空", file=sys.stderr)
        return 2

    extras = _extra_files(root)
    extra_problems: List[str] = []
    for rel, _path in extras:
        if not rel.startswith(EXTRA_PREFIXES):
            extra_problems.append("扩展文件不在允许前缀内：%s" % rel)
            continue
        reason = forbidden_reason(rel)
        if reason:
            extra_problems.append("扩展文件禁止入包：%s（%s）" % (rel, reason))
    hits = reject_scan(root) + _manifest_path_problems(files) + _manifest_file_problems(root, files) + extra_problems
    if hits:
        print("拒绝打包：发现 %d 处问题，未生成 zip" % len(hits), file=sys.stderr)
        for line in hits:
            print("  " + line, file=sys.stderr)
        return 2

    target = Path(args.out).expanduser().resolve() if args.out else root / "dist" / ("dailybrief-%s.zip" % version)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / ("%s.tmp-%d" % (target.name, os.getpid()))
    try:
        counts = write_zip(tmp, root, files, manifest_bytes, extras)
        problems = _verify_module().check(root, args.tag, tmp)
        if problems:
            print("打包自检失败：%d 项" % len(problems), file=sys.stderr)
            for line in problems:
                print("  - " + line, file=sys.stderr)
            return 2
        os.replace(str(tmp), str(target))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    print(
        "packed=%d manifest=1 extra=%d target=%s sha256=%s"
        % (counts["manifest"] + counts["extra"], counts["extra"], target, digest)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
