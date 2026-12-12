"""Verify tag, VERSION, manifest and zip agree before publishing."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack import forbidden_reason  # noqa: E402

PACKAGE_PREFIX = "news-summary/"
# Release files that ship without being listed in manifest.json (runtime
# files are listed; docs/tests/CI are not).  Anything else is rejected.
ZIP_EXTRA_FILES = {
    "VERSION",
    "manifest.json",
    "README.md",
    "CHANGELOG.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    ".gitignore",
    "result/.gitkeep",
}
ZIP_EXTRA_PREFIXES = ("tests/", "tools/", "examples/", ".github/")


def zip_extra_allowed(rel: str) -> bool:
    if rel in ZIP_EXTRA_FILES:
        return True
    return any(rel.startswith(prefix) for prefix in ZIP_EXTRA_PREFIXES)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalized_tag(tag: str) -> str:
    text = (tag or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    return text


def check(root: Path, tag: str, zip_path: Path) -> List[str]:
    problems: List[str] = []
    version_file = root / "VERSION"
    if not version_file.is_file():
        return ["缺少 VERSION"]
    version = version_file.read_text(encoding="utf-8").strip()
    if not version:
        problems.append("VERSION 为空")
    if tag and normalized_tag(tag) != version:
        problems.append("tag %s 与 VERSION %s 不一致" % (tag, version))

    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        problems.append("缺少 manifest.json")
        return problems
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return problems + ["manifest.json 无法解析：%s" % exc]
    if str(manifest.get("version") or "") != version:
        problems.append(
            "manifest.version %s 与 VERSION %s 不一致" % (manifest.get("version"), version)
        )
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        return problems + ["manifest.files 为空"]
    try:
        declared = int(manifest.get("file_count"))
    except (TypeError, ValueError):
        declared = -1
    if declared != len(files):
        problems.append("file_count %s 与 files 数量 %d 不一致" % (declared, len(files)))

    for entry in files:
        if not isinstance(entry, dict):
            problems.append("manifest 条目不是对象")
            continue
        rel = str(entry.get("path") or "")
        expected = str(entry.get("sha256") or "")
        if not rel or not expected:
            problems.append("manifest 条目缺少 path/sha256：%r" % entry)
            continue
        target = root / rel
        if not target.is_file():
            problems.append("manifest 列出的文件不存在：%s" % rel)
            continue
        actual = sha256_file(target)
        if actual != expected:
            problems.append("SHA-256 不匹配：%s" % rel)
        size = entry.get("bytes")
        if isinstance(size, int) and size != target.stat().st_size:
            problems.append("字节数不匹配：%s" % rel)

    manifest_paths = {str(entry.get("path") or "") for entry in files if isinstance(entry, dict)}
    declared_hashes: Dict[str, str] = {}
    declared_bytes: Dict[str, int] = {}
    for entry in files:
        if not isinstance(entry, dict):
            continue
        rel = str(entry.get("path") or "")
        if not rel:
            continue
        declared_hashes[rel] = str(entry.get("sha256") or "")
        size = entry.get("bytes")
        if isinstance(size, int):
            declared_bytes[rel] = size
    if zip_path:
        if not zip_path.is_file():
            problems.append("缺少 zip：%s" % zip_path)
        else:
            with zipfile.ZipFile(zip_path) as archive:
                names = [name for name in archive.namelist() if not name.endswith("/")]
                for name in names:
                    if not name.startswith(PACKAGE_PREFIX):
                        problems.append("zip 条目不在 %s 下：%s" % (PACKAGE_PREFIX, name))
                        continue
                    rel = name[len(PACKAGE_PREFIX) :]
                    reason = forbidden_reason(rel)
                    if reason:
                        problems.append("zip 内含禁止文件：%s（%s）" % (name, reason))
                        continue
                    if rel in manifest_paths:
                        # Same name, different bytes is exactly the attack this
                        # check exists for: hash the content inside the zip.
                        try:
                            data = archive.read(name)
                        except (KeyError, OSError, zipfile.BadZipFile) as exc:
                            problems.append("zip 条目无法读取：%s（%s）" % (name, exc))
                            continue
                        expected = declared_hashes.get(rel) or ""
                        if expected and hashlib.sha256(data).hexdigest() != expected:
                            problems.append("zip 内容哈希不匹配：%s" % rel)
                        if rel in declared_bytes and declared_bytes[rel] != len(data):
                            problems.append("zip 内容字节数不匹配：%s" % rel)
                    elif not zip_extra_allowed(rel):
                        problems.append("zip 含清单外文件：%s" % name)
            inside = {name[len(PACKAGE_PREFIX) :] for name in names if name.startswith(PACKAGE_PREFIX)}
            for rel in sorted(manifest_paths):
                if rel and rel not in inside:
                    problems.append("zip 缺少 manifest 文件：%s" % rel)
    return problems


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验 tag/VERSION/manifest/zip 一致性")
    parser.add_argument("--tag", default="", help="发布 tag，例如 v6.3.0")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--zip", dest="zip_path", default="")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    root = Path(args.root).expanduser().resolve()
    problems = check(root, args.tag, Path(args.zip_path).expanduser().resolve() if args.zip_path else None)
    if problems:
        print("校验失败：%d 项" % len(problems))
        for line in problems:
            print("  - " + line)
        return 1
    print("校验通过：version=%s" % (root / "VERSION").read_text(encoding="utf-8").strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
