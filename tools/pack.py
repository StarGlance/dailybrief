"""Build the release zip, refusing to ship private or runtime data."""
from __future__ import annotations

import os
import stat
import sys
import zipfile
from pathlib import Path
from typing import Iterable, List

ROOT = Path(__file__).resolve().parent.parent
# Never part of a package, but not private either: repository/CI plumbing.
SKIP_DIRS = {".git", "__pycache__", "dist"}
# Hard stops: a package must not contain these at all.
FORBIDDEN_DIRS = {".news-summary", "logs", "cache", "inbox", "backups", "covers"}
FORBIDDEN_FILES = {
    "设置.json",
    "设置.last-good.json",
    ".env",
    ".env.local",
    ".DS_Store",
    "Thumbs.db",
}
FORBIDDEN_SUFFIXES = (".db", ".db-wal", ".db-shm", ".log", ".sqlite", ".sqlite3")
RESULT_DIR = "result"
RESULT_ALLOWED = {"result/.gitkeep"}


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def forbidden_reason(rel: str) -> str:
    """Why a path must not ship, or "" when it is fine."""
    parts = rel.split("/")
    name = parts[-1]
    for part in parts[:-1]:
        if part in FORBIDDEN_DIRS:
            return "禁止目录 %s/" % part
    if name in FORBIDDEN_FILES:
        return "私人设置或环境文件"
    lowered = name.lower()
    if lowered.endswith(FORBIDDEN_SUFFIXES):
        return "数据库或日志文件"
    if parts[0] == RESULT_DIR and rel not in RESULT_ALLOWED:
        return "result/ 只允许 .gitkeep（请用 --out 生成产物）"
    return ""


def _skipped(rel: str) -> bool:
    parts = rel.split("/")
    if any(part in SKIP_DIRS or part.startswith("_") for part in parts[:-1]):
        return True
    if parts[0] == RESULT_DIR and rel not in RESULT_ALLOWED:
        return True
    return False


def _dir_pruned(rel: str) -> bool:
    """Directories that are never scanned: repo plumbing and private trees."""
    return any(part in SKIP_DIRS or part.startswith("_") for part in rel.split("/"))


def _parents_pruned(rel: str) -> bool:
    """File rule: only the directories above it can exclude a file."""
    return any(
        part in SKIP_DIRS or part.startswith("_") for part in rel.split("/")[:-1]
    )


def _is_link(path: Path) -> bool:
    """Symlink or any Windows reparse point (junction), either may point outside."""
    try:
        if path.is_symlink():
            return True
        info = path.lstat()
    except OSError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def iter_payload(root: Path) -> Iterable[Path]:
    """Files that would go into the zip, in a stable order.

    os.walk(followlinks=False) plus an explicit is_symlink check: zipfile.write
    follows links, so a symlinked file would ship content from outside the repo.
    """
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(current)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not _dir_pruned(_rel(base / name, root)) and not _is_link(base / name)
        )
        for name in sorted(filenames):
            path = base / name
            rel = _rel(path, root)
            if path.suffix == ".zip" or _is_link(path) or _skipped(rel):
                continue
            yield path


def scan_forbidden(root: Path) -> List[str]:
    """Every private/runtime file or symlink that would leak, before zipping."""
    hits: List[str] = []
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(current)
        kept: List[str] = []
        for name in sorted(dirnames):
            path = base / name
            rel = _rel(path, root)
            # Link check first: a link named "_x" or inside a skipped tree must
            # still be refused, never silently dropped.
            if _is_link(path):
                hits.append("%s（符号链接或重解析点（可能指向仓库外））" % rel)
                continue
            if _dir_pruned(rel):
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = base / name
            rel = _rel(path, root)
            if _is_link(path):
                hits.append("%s（符号链接或重解析点（可能指向仓库外））" % rel)
                continue
            if _parents_pruned(rel):
                continue
            if path.suffix == ".zip":
                continue
            reason = forbidden_reason(rel)
            if reason:
                hits.append("%s（%s）" % (rel, reason))
    return hits


def parse_args(argv: List[str]) -> tuple:
    root = ROOT
    rest: List[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--root" and index + 1 < len(argv):
            root = Path(argv[index + 1]).expanduser().resolve()
            index += 2
            continue
        rest.append(token)
        index += 1
    target = Path(rest[0]) if rest else root / "dist" / "news-summary.zip"
    return root, target


def main(argv: List[str] | None = None) -> int:
    root, target = parse_args(list(sys.argv[1:] if argv is None else argv))
    if not (root / "scripts" / "cli.py").exists():
        print("拒绝打包：%s 不是 skill 根目录" % root, file=sys.stderr)
        return 2
    hits = scan_forbidden(root)
    if hits:
        print("拒绝打包：发现 %d 个私人/运行时文件或符号链接，未生成 zip" % len(hits), file=sys.stderr)
        for line in hits:
            print("  " + line, file=sys.stderr)
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in iter_payload(root):
            archive.write(path, "news-summary/" + _rel(path, root))
            count += 1
    print("packed=%d target=%s" % (count, target))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
