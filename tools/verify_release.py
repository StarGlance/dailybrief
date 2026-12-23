#!/usr/bin/env python3
"""校验发布 zip：结构、前缀、重复规范化路径、EOCD、符号链接、压缩比、manifest 逐文件哈希与版本。

用法：python3 tools/verify_release.py dailybrief-8.0.0.zip [--sha256 HEX] [--tag v8.0.0]
失败时打印问题列表并以退出码 1 结束；通过退出码 0。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import stat
import struct
import sys

sys.dont_write_bytecode = True
import zipfile
import zlib
from pathlib import Path
from typing import Any, Dict, List

PREFIX = "dailybrief/"
FIXED_DATE = (2026, 1, 1, 0, 0, 0)
MAX_ENTRIES = 4000
MAX_TOTAL_BYTES = 96 * 1024 * 1024
MAX_ENTRY_BYTES = 32 * 1024 * 1024
MAX_RATIO = 200.0
RATIO_FLOOR_BYTES = 1024 * 1024  # 小于 1 MB 的条目不做压缩比判定，避免小文本误报
FORBIDDEN_PARTS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv"}
FORBIDDEN_TOP = {"config.json", "database", "result", "staging", "dist"}
FORBIDDEN_NAMES = {".DS_Store", ".dailybrief.lock", "config.json"}
# 随包发布的依赖锁定文件允许存在；其余 *.lock 一律视为锁文件拒绝
ALLOWED_LOCK_NAMES = {"requirements.lock", "requirements-dev.lock", "requirements-image.lock"}
FORBIDDEN_SUFFIXES = (".pyc", ".pyo", ".log", ".tmp", ".swp", ".swo", ".bak", "~")
DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _fail(errors: List[str], message: str) -> None:
    errors.append(message)


def _check_eocd(raw: bytes, errors: List[str]) -> None:
    """要求 EOCD 正好落在文件末尾且不带注释/尾部数据。"""
    if len(raw) < 22:
        _fail(errors, "zip 过短，缺少 EOCD 结束记录")
        return
    if raw[-22:-18] != b"PK\x05\x06":
        _fail(errors, "缺少 EOCD 结束记录或 zip 含尾随数据/注释")
        return
    comment_len = struct.unpack("<H", raw[-2:])[0]
    if comment_len != 0:
        _fail(errors, "zip 含 EOCD 注释（%d 字节），发布包不允许" % comment_len)


def _check_entry_path(name: str, errors: List[str]) -> str:
    """校验并返回去掉前缀后的相对路径；不合法时返回空串。"""
    if name != name.strip() or "\x00" in name or "\\" in name:
        _fail(errors, "非法路径（空白/NUL/反斜杠）：%r" % name)
        return ""
    if name.startswith("/") or DRIVE_RE.match(name):
        _fail(errors, "非法绝对路径或盘符：%s" % name)
        return ""
    if not name.startswith(PREFIX):
        _fail(errors, "条目不在顶层目录 %s 下：%s" % (PREFIX, name))
        return ""
    rel = name[len(PREFIX):]
    if not rel:
        return ""
    body = rel[:-1] if rel.endswith("/") else rel
    if not body or "//" in body or body.startswith("/"):
        _fail(errors, "路径未规范化：%s" % name)
        return ""
    parts = body.split("/")
    if any(part in ("", ".", "..") for part in parts):
        _fail(errors, "非法路径：%s" % name)
        return ""
    normalized = posixpath.normpath(name)
    if normalized != name.rstrip("/"):
        _fail(errors, "路径未规范化：%s" % name)
        return ""
    return rel


def verify(zip_path: Path, expected_sha256: str = "", expected_tag: str = "") -> Dict[str, Any]:
    zip_path = Path(zip_path)
    errors: List[str] = []
    result: Dict[str, Any] = {"ok": False, "zip": str(zip_path), "errors": errors}
    if not zip_path.is_file():
        _fail(errors, "zip 不存在：%s" % zip_path)
        return result
    raw = zip_path.read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    result["sha256"] = actual_sha
    result["bytes"] = len(raw)
    if expected_sha256 and actual_sha.lower() != expected_sha256.lower():
        _fail(errors, "--sha256 不匹配：期望 %s，实际 %s" % (expected_sha256, actual_sha))
    _check_eocd(raw, errors)
    try:
        archive = zipfile.ZipFile(zip_path, "r")
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        _fail(errors, "zip 无法打开：%s" % exc)
        return result
    with archive:
        try:
            bad = archive.testzip()
        except (zipfile.BadZipFile, zlib.error, OSError, ValueError, RuntimeError) as exc:
            _fail(errors, "zip 压缩流损坏：%s" % exc)
            bad = "__exception__"
        if bad not in (None, "__exception__"):
            _fail(errors, "CRC 校验失败：%s" % bad)
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(names) > MAX_ENTRIES:
            _fail(errors, "条目过多：%d（上限 %d）" % (len(names), MAX_ENTRIES))
        if names != sorted(names, key=lambda name: (name.lower(), name)):
            _fail(errors, "zip 条目未按规范排序")
        seen_names = set()
        seen_norm = set()
        for name in names:
            if name in seen_names:
                _fail(errors, "存在重复条目：%s" % name)
            seen_names.add(name)
            norm_key = posixpath.normpath(name.replace("\\", "/")).lower()
            if norm_key in seen_norm:
                _fail(errors, "存在重复规范化路径：%s" % name)
            seen_norm.add(norm_key)
        total = 0
        total_compressed = 0
        files: Dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            name = info.filename
            rel = _check_entry_path(name, errors)
            if not rel:
                continue
            parts = rel.rstrip("/").split("/")
            if parts[0] in FORBIDDEN_TOP:
                _fail(errors, "包含禁止打包目录/文件：%s" % rel)
            if any(part in FORBIDDEN_PARTS for part in parts):
                _fail(errors, "包含缓存/仓库/虚拟环境目录：%s" % rel)
            if parts[-1] in FORBIDDEN_NAMES or (parts[-1].endswith(".lock") and parts[-1] not in ALLOWED_LOCK_NAMES) or rel.endswith(FORBIDDEN_SUFFIXES):
                _fail(errors, "包含运行时/临时/日志/锁文件：%s" % rel)
            mode = info.external_attr >> 16
            file_type = stat.S_IFMT(mode)
            if stat.S_ISLNK(mode):
                _fail(errors, "包含符号链接条目：%s" % rel)
                continue
            if info.is_dir():
                if file_type not in (0, stat.S_IFDIR):
                    _fail(errors, "目录条目类型异常：%s" % rel)
                continue
            if file_type not in (0, stat.S_IFREG):
                _fail(errors, "条目不是普通文件：%s" % rel)
                continue
            if info.date_time != FIXED_DATE:
                _fail(errors, "时间戳不是固定值：%s" % rel)
            if info.file_size > MAX_ENTRY_BYTES:
                _fail(errors, "单文件解压后过大：%s（%d 字节）" % (rel, info.file_size))
            if info.compress_size < 0:
                _fail(errors, "压缩大小异常：%s" % rel)
            elif info.file_size >= RATIO_FLOOR_BYTES and info.compress_size > 0:
                if info.file_size / float(info.compress_size) > MAX_RATIO:
                    _fail(errors, "压缩比过高（疑似压缩炸弹）：%s" % rel)
            elif info.file_size >= RATIO_FLOOR_BYTES and info.compress_size == 0:
                _fail(errors, "压缩大小异常：%s" % rel)
            total += info.file_size
            total_compressed += max(0, info.compress_size)
            files[rel] = info
        if total > MAX_TOTAL_BYTES:
            _fail(errors, "解压总大小超过上限：%d" % total)
        if total >= RATIO_FLOOR_BYTES * 4 and total_compressed > 0 and total / float(total_compressed) > MAX_RATIO:
            _fail(errors, "整包压缩比过高（疑似压缩炸弹）：%.1f" % (total / float(total_compressed)))
        manifest_info = files.get("manifest.json")
        if manifest_info is None:
            _fail(errors, "缺少 manifest.json")
            return result
        try:
            manifest = json.loads(archive.read(manifest_info).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, zipfile.BadZipFile, zlib.error, OSError, RuntimeError) as exc:
            _fail(errors, "manifest.json 无法解析：%s" % exc)
            return result
        version_info = files.get("VERSION")
        if version_info is None:
            _fail(errors, "缺少 VERSION")
            version_text = ""
        else:
            try:
                version_text = archive.read(version_info).decode("utf-8", "replace").strip()
            except (zipfile.BadZipFile, zlib.error, OSError, RuntimeError) as exc:
                _fail(errors, "VERSION 读取失败：%s" % exc)
                version_text = ""
        manifest_version = str(manifest.get("version") or "")
        if not version_text or manifest_version != version_text:
            _fail(errors, "版本不一致：VERSION=%r manifest=%r" % (version_text, manifest_version))
        if expected_tag and expected_tag.lstrip("v") != manifest_version:
            _fail(errors, "--tag 与版本不一致：tag=%s version=%s" % (expected_tag, manifest_version))
        result["version"] = manifest_version
        rows = manifest.get("files")
        if not isinstance(rows, list) or not rows:
            _fail(errors, "manifest.files 为空或格式错误")
            rows = []
        manifest_paths = [str(row.get("path") or "") for row in rows if isinstance(row, dict)]
        if len(manifest_paths) != len(rows):
            _fail(errors, "manifest.files 含非对象条目")
        if manifest_paths != sorted(manifest_paths, key=lambda rel: (rel.lower(), rel)):
            _fail(errors, "manifest 文件清单未排序")
        if len(set(manifest_paths)) != len(manifest_paths):
            _fail(errors, "manifest 含重复路径")
        for rel in manifest_paths:
            if rel.startswith("/") or "\\" in rel or ".." in rel.split("/") or DRIVE_RE.match(rel):
                _fail(errors, "manifest 含非法路径：%s" % rel)
        manifest_set = set(manifest_paths)
        archive_files = set(files) - {"manifest.json"}
        extra = sorted(archive_files - manifest_set)
        missing = sorted(manifest_set - archive_files)
        if extra:
            _fail(errors, "zip 含 manifest 之外的文件：%s" % "、".join(extra[:5]))
        if missing:
            _fail(errors, "manifest 列出的文件缺失：%s" % "、".join(missing[:5]))
        if "manifest.json" in manifest_set:
            _fail(errors, "manifest 不应列出自身")
        for row in rows:
            if not isinstance(row, dict):
                continue
            rel = str(row.get("path") or "")
            info = files.get(rel)
            if info is None or rel == "manifest.json":
                continue
            try:
                data = archive.read(info)
            except (zipfile.BadZipFile, zlib.error, OSError, ValueError, RuntimeError) as exc:
                _fail(errors, "%s 读取失败：%s" % (rel, exc))
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest != row.get("sha256"):
                _fail(errors, "%s 哈希不符" % rel)
            if int(row.get("bytes", -1)) != len(data):
                _fail(errors, "%s 字节数不符" % rel)
        result["files"] = len(rows)
        result["entries"] = len(infos)
    result["ok"] = not errors
    return result


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验 DailyBrief 发布 zip")
    parser.add_argument("zip", help="zip 路径")
    parser.add_argument("--sha256", default="", help="期望的 zip 文件 sha256（可选）")
    parser.add_argument("--tag", default="", help="期望的发布 tag（如 v8.0.0），去掉前缀 v 后须等于 VERSION")
    args = parser.parse_args(argv)
    result = verify(Path(args.zip), args.sha256, args.tag)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())