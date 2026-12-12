"""Workspace paths, path safety, atomic writes, and snapshot names."""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

SKILL_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_ROOT / "assets"
REFERENCES_DIR = SKILL_ROOT / "references"
RESULT_DIR_NAME = "result"

SNAPSHOT_PATTERNS = {
    "db": re.compile(r"^news-\d{8}-\d{6}(?:-\d{3})?\.db$"),
    "config": re.compile(r"^设置-\d{8}-\d{6}(?:-\d{3})?\.json$"),
}
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024


class PathError(ValueError):
    pass


def resolve_workspace(value: Optional[str] = None, create: bool = False) -> Path:
    raw = value or os.environ.get("NEWS_SUMMARY_WORKSPACE") or ""
    root = Path(raw).expanduser() if raw else Path.cwd()
    root = root.resolve()
    if root.exists() and not root.is_dir():
        raise PathError("工作区不是目录：%s" % root)
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def state_dir(workspace: Path) -> Path:
    return workspace / ".news-summary"


def _can_write_dir(path: Path) -> bool:
    """Check writability without creating anything (read commands must stay clean)."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return os.access(str(probe), os.W_OK)
    except OSError:
        return False


def output_root(workspace: Path, out: Optional[str] = None) -> Path:
    """Where deliverables live: --out, env, <skill>/result, then <workspace>/result."""
    if out:
        return Path(out).expanduser().resolve()
    env = os.environ.get("NEWS_SUMMARY_OUTPUT")
    if env:
        return Path(env).expanduser().resolve()
    preferred = SKILL_ROOT / RESULT_DIR_NAME
    if preferred.exists() or _can_write_dir(preferred):
        return preferred
    return workspace / RESULT_DIR_NAME


def ensure_dirs(workspace: Path, out: Optional[str] = None) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    for path in (
        state_dir(workspace),
        covers_dir(workspace),
        backups_dir(workspace),
        logs_dir(workspace),
        cache_dir(workspace),
        inbox_dir(workspace),
    ):
        path.mkdir(parents=True, exist_ok=True)
    try:
        (output_root(workspace, out) / "归档").mkdir(parents=True, exist_ok=True)
    except OSError:
        (workspace / RESULT_DIR_NAME / "归档").mkdir(parents=True, exist_ok=True)


def settings_path(workspace: Path) -> Path:
    return workspace / "设置.json"


def last_good_settings_path(workspace: Path) -> Path:
    return state_dir(workspace) / "设置.last-good.json"


def db_path(workspace: Path) -> Path:
    return state_dir(workspace) / "news.db"


def entry_path(workspace: Path, out: Optional[str] = None) -> Path:
    return output_root(workspace, out) / "信息总结.html"


def archive_path(workspace: Path, date: str, out: Optional[str] = None) -> Path:
    return output_root(workspace, out) / "归档" / ("信息总结-%s.html" % date)


def logs_dir(workspace: Path) -> Path:
    return state_dir(workspace) / "logs"


def backups_dir(workspace: Path) -> Path:
    return state_dir(workspace) / "backups"


def cache_dir(workspace: Path) -> Path:
    return state_dir(workspace) / "cache"


def covers_dir(workspace: Path) -> Path:
    return state_dir(workspace) / "covers"


def inbox_dir(workspace: Path) -> Path:
    return state_dir(workspace) / "inbox"


def onboarding_path(workspace: Path) -> Path:
    return state_dir(workspace) / "onboarding.json"


def is_within(root: Path, path: Path) -> bool:
    try:
        root_s = os.path.realpath(str(root))
        path_s = os.path.realpath(str(path))
        return os.path.commonpath([root_s, path_s]) == root_s
    except (ValueError, OSError):
        return False


def safe_join(root: Path, *parts: str) -> Path:
    candidate = root.joinpath(*parts)
    if not is_within(root, candidate):
        raise PathError("路径越界：%s" % candidate)
    return candidate


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path = path.absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".%s." % path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, str(path))
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return path


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    path = path.absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".%s." % path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, str(path))
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return path


def read_json(path: Path, default: Optional[Dict[str, Any]] = None, max_bytes: int = 1024 * 1024) -> Dict[str, Any]:
    if not path.exists():
        return default if default is not None else {}
    if path.stat().st_size > max_bytes:
        raise PathError("JSON 文件过大：%s" % path)
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise PathError("JSON 顶层必须是对象：%s" % path)
    return data


def write_json(path: Path, data: Dict[str, Any]) -> Path:
    return atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def unique_backup_path(folder: Path, prefix: str, suffix: str) -> Path:
    """Timestamped backup name with -NNN collision suffix; shared by store/doctor."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder / ("%s-%s%s" % (prefix, stamp, suffix))
    if target.exists():
        for index in range(1, 1000):
            candidate = folder / ("%s-%s-%03d%s" % (prefix, stamp, index, suffix))
            if not candidate.exists():
                return candidate
        raise PathError("无法创建唯一备份名")
    return target


def validate_snapshot_name(name: str, kind: str) -> str:
    if kind not in SNAPSHOT_PATTERNS:
        raise PathError("未知快照类型：%s" % kind)
    text = str(name or "").strip()
    if not text or len(text) > 120 or any(ord(ch) < 32 for ch in text):
        raise PathError("快照名不合法")
    if text in (".", "..") or "/" in text or "\\" in text or ":" in text:
        raise PathError("快照名不合法")
    if not SNAPSHOT_PATTERNS[kind].match(text):
        raise PathError("快照名不合法：%s" % text)
    return text


def list_snapshots(folder: Path, kind: str) -> List[Path]:
    if not folder.exists():
        return []
    pattern = "news-*.db" if kind == "db" else "设置-*.json"
    result = []
    for path in folder.glob(pattern):
        try:
            validate_snapshot_name(path.name, kind)
            if path.is_symlink():
                continue
            result.append(path)
        except PathError:
            continue
    return sorted(result, key=lambda item: item.name)


def resolve_snapshot(folder: Path, name: str = "latest", kind: str = "db") -> Path:
    folder = folder.resolve()
    if name in ("", "latest"):
        candidates = list_snapshots(folder, kind)
        if not candidates:
            raise PathError("没有可用的快照")
        candidate = candidates[-1]
    else:
        candidate = safe_join(folder, validate_snapshot_name(name, kind))
    if candidate.is_symlink():
        raise PathError("拒绝符号链接快照")
    if not candidate.exists() or not candidate.is_file():
        raise PathError("快照不存在：%s" % candidate)
    if candidate.stat().st_size > MAX_SNAPSHOT_BYTES:
        raise PathError("快照过大")
    if candidate.resolve().parent != folder:
        raise PathError("快照目录越界")
    if not is_within(folder, candidate):
        raise PathError("快照目录越界")
    return candidate
