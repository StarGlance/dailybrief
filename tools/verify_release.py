#!/usr/bin/env python3
"""Verify tag, VERSION, manifest and zip agree before publishing."""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Never leave tools/__pycache__ behind: pack refuses to ship a tree that has it.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack import forbidden_reason  # noqa: E402

PACKAGE_PREFIX = "dailybrief/"
EOCD_SIGNATURE = b"PK\x05\x06"
EOCD_MIN_SIZE = 22
ZIP_MAX_COMMENT = 65535
ZIP_EXTRA_FILES = {"manifest.json"}
ZIP_EXTRA_PREFIXES = ("tests/", "tools/", "docs/")


def zip_extra_allowed(rel: str) -> bool:
    """Extras allowed beyond manifest hashes: manifest.json and source trees.

    Files under tests/, tools/ and docs/ ship with the release but are not
    covered by manifest hashes; forbidden_reason still rejects runtime data,
    caches, logs and links there.
    """
    return rel in ZIP_EXTRA_FILES or (rel.startswith(ZIP_EXTRA_PREFIXES) and not forbidden_reason(rel))


def normalized_tag(tag: str) -> str:
    text = (tag or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    return text


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return _sha256(path.read_bytes())


def _root_problems(root: Path, version: str) -> Tuple[List[str], Dict[str, str], Dict[str, int], str]:
    """Check every manifest entry against disk; return declared hashes/sizes."""
    problems: List[str] = []
    hashes: Dict[str, str] = {}
    sizes: Dict[str, int] = {}
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return ["缺少 manifest.json"], hashes, sizes, ""
    manifest_text = manifest_path.read_text(encoding="utf-8")
    try:
        manifest = json.loads(manifest_text)
    except ValueError as exc:
        return ["manifest.json 无法解析：%s" % exc], hashes, sizes, ""
    if str(manifest.get("version") or "") != version:
        problems.append("manifest.version %s 与 VERSION %s 不一致" % (manifest.get("version"), version))
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        problems.append("manifest.files 为空")
        return problems, hashes, sizes, manifest_text
    try:
        declared_count = int(manifest.get("file_count"))
    except (TypeError, ValueError):
        declared_count = -1
    if declared_count != len(files):
        problems.append("file_count %s 与 files 数量 %d 不一致" % (manifest.get("file_count"), len(files)))
    for entry in files:
        if not isinstance(entry, dict):
            problems.append("manifest 条目不是对象")
            continue
        rel = str(entry.get("path") or "")
        expected = str(entry.get("sha256") or "")
        if not rel or not expected:
            problems.append("manifest 条目缺少 path/sha256：%r" % (entry,))
            continue
        hashes[rel] = expected
        if isinstance(entry.get("bytes"), int):
            sizes[rel] = entry["bytes"]
        target = root / rel
        if not target.is_file():
            problems.append("manifest 列出的文件不存在：%s" % rel)
            continue
        data = target.read_bytes()
        if _sha256(data) != expected:
            problems.append("SHA-256 不匹配：%s" % rel)
        if isinstance(entry.get("bytes"), int) and entry["bytes"] != len(data):
            problems.append("字节数不匹配：%s" % rel)
    return problems, hashes, sizes, manifest_text


def _zip_entries(archive: zipfile.ZipFile, problems: List[str]) -> List[Tuple[str, str]]:
    """(entry name, relative path) for real file entries; reports duplicates."""
    rows: List[Tuple[str, str]] = []
    seen = set()
    for name in archive.namelist():
        if name.endswith("/"):
            continue
        if name in seen:
            problems.append("zip 内重复条目：%s" % name)
            continue
        seen.add(name)
        if not name.startswith(PACKAGE_PREFIX):
            problems.append("zip 条目不在 %s 下：%s" % (PACKAGE_PREFIX, name))
            continue
        rows.append((name, name[len(PACKAGE_PREFIX):]))
    return rows


def _zip_eocd_problems(raw: bytes) -> List[str]:
    """Reject zip comments and any trailing bytes after the EOCD record."""
    if len(raw) < EOCD_MIN_SIZE:
        return ["zip 缺少 EOCD：文件过短（%d 字节）" % len(raw)]
    start = max(0, len(raw) - EOCD_MIN_SIZE - ZIP_MAX_COMMENT)
    found = None
    pos = raw.rfind(EOCD_SIGNATURE, start)
    while pos != -1:
        if pos + EOCD_MIN_SIZE <= len(raw):
            fields = struct.unpack_from("<4sHHHHLLH", raw, pos)
            _sig, disk_no, cd_disk, entries_disk, entries_total, cd_size, cd_offset, comment_len = fields
            central_ok = entries_total == 0 or (
                cd_offset + 4 <= len(raw) and raw[cd_offset : cd_offset + 4] == b"PK\x01\x02"
            )
            if (
                disk_no == 0
                and cd_disk == 0
                and entries_disk == entries_total
                and cd_offset + cd_size == pos
                and central_ok
            ):
                found = (pos, comment_len)
                break
        if pos <= start:
            break
        pos = raw.rfind(EOCD_SIGNATURE, start, pos)
    if found is None:
        return ["zip 缺少可识别的 EOCD（结构不完整）"]
    pos, comment_len = found
    problems: List[str] = []
    if comment_len:
        problems.append("zip 末尾包含注释（%d 字节）" % comment_len)
    expected_end = pos + EOCD_MIN_SIZE + comment_len
    if expected_end < len(raw):
        problems.append("zip 末尾有多余数据（%d 字节）" % (len(raw) - expected_end))
    elif expected_end > len(raw):
        problems.append("zip EOCD 声明的注释长度超过文件末尾")
    return problems


def _zip_problems(
    zip_path: Path,
    hashes: Dict[str, str],
    sizes: Dict[str, int],
    manifest_text: str,
) -> List[str]:
    if not zip_path.is_file():
        return ["缺少 zip：%s" % zip_path]
    try:
        raw = zip_path.read_bytes()
    except OSError as exc:
        return ["zip 无法读取：%s" % exc]
    problems: List[str] = _zip_eocd_problems(raw)
    try:
        archive = zipfile.ZipFile(str(zip_path))
    except (zipfile.BadZipFile, OSError) as exc:
        return problems + ["zip 无法打开：%s" % exc]
    with archive:
        rows = _zip_entries(archive, problems)
        inside = set()
        for name, rel in rows:
            reason = forbidden_reason(rel)
            if reason:
                problems.append("zip 内含禁止文件：%s（%s）" % (name, reason))
                continue
            inside.add(rel)
            try:
                data = archive.read(name)
            except (KeyError, OSError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
                problems.append("zip 条目无法读取：%s（%s）" % (name, exc))
                continue
            if rel in hashes:
                if _sha256(data) != hashes[rel]:
                    problems.append("zip 内容哈希不匹配：%s" % rel)
                if rel in sizes and sizes[rel] != len(data):
                    problems.append("zip 内容字节数不匹配：%s" % rel)
            elif rel == "manifest.json":
                if manifest_text and data.decode("utf-8", errors="replace") != manifest_text:
                    problems.append("zip 内 manifest.json 与根目录不一致")
            elif not zip_extra_allowed(rel):
                problems.append("zip 含清单外文件：%s" % name)
        for rel in sorted(hashes):
            if rel not in inside:
                problems.append("zip 缺少 manifest 文件：%s" % rel)
        if "manifest.json" not in inside:
            problems.append("zip 缺少 manifest.json")
    return problems


def check(
    root: Path, tag: str = "", zip_path: Optional[Path] = None, expected_sha256: str = ""
) -> List[str]:
    """All problems found; an empty list means the release is consistent."""
    problems: List[str] = []
    version_file = root / "VERSION"
    if not version_file.is_file():
        return ["缺少 VERSION"]
    version = version_file.read_text(encoding="utf-8").strip()
    if not version:
        problems.append("VERSION 为空")
    if tag and normalized_tag(tag) != version:
        problems.append("tag %s 与 VERSION %s 不一致" % (tag, version))
    root_problems, hashes, sizes, manifest_text = _root_problems(root, version)
    problems.extend(root_problems)
    if zip_path is not None:
        expected = str(expected_sha256 or "").strip().lower()
        if expected and zip_path.is_file():
            actual = sha256_file(zip_path)
            if actual.lower() != expected:
                problems.append(
                    "zip 全文件 SHA-256 与 --sha256 不一致：期望 %s，实际 %s" % (expected, actual)
                )
        if not manifest_text:
            problems.append("manifest 不可用，无法校验 zip")
        else:
            problems.extend(_zip_problems(zip_path, hashes, sizes, manifest_text))
    return problems


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="校验 tag/VERSION/manifest/zip 一致性")
    parser.add_argument("--tag", default="", help="发布 tag，例如 v7.0.0-beta.4")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--zip", dest="zip_path", default="")
    parser.add_argument("--sha256", dest="expected_sha256", default="", help="pack 输出的整包 sha256，用于锚定文件")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    root = Path(args.root).expanduser().resolve()
    zip_path = Path(args.zip_path).expanduser().resolve() if args.zip_path else None
    problems = check(root, args.tag, zip_path, args.expected_sha256)
    if problems:
        print("校验失败：%d 项" % len(problems))
        for line in problems:
            print("  - " + line)
        return 1
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    print("校验通过：version=%s" % version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
