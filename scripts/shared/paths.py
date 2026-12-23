"""路径规则与目录布局（仅标准库；不做文件读写，不做锁）。"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

from shared.constants import MIN_RANDOM_HEX

SKILL_ROOT = Path(__file__).resolve().parent.parent.parent

LOCK_NAME = ".dailybrief.lock"
CONFIG_NAME = "config.json"
DATABASE_NAME = "database"
RESULT_NAME = "result"
HOT_DIR_NAME = "热榜"
UP_DIR_NAME = "up主"
RSS_DIR_NAME = "rss"
COVERS_DIR_NAME = "covers"
STATE_NAME = "_state.json"
STAGING_DIR_NAME = "staging"
SCHEMAS_DIR_NAME = "schemas"
TEMPLATE_DIR_NAME = "assets/template"
REFERENCES_DIR_NAME = "references"

DATE_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SNAPSHOT_NAME_RE = re.compile(r"^\d{3}\.json$")
ISSUE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-第(\d+)期\.html$")
RUN_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{%d,}$" % MIN_RANDOM_HEX)
MEDIA_FILE_RE = re.compile(r"^[0-9a-f]{40}\.(?:jpg|png|webp)$")

_UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED_WINDOWS = frozenset(
    ["con", "prn", "aux", "nul"]
    + ["com%d" % index for index in range(1, 10)]
    + ["lpt%d" % index for index in range(1, 10)]
)


class PathError(ValueError):
    pass


def issue_file_name(date_str: str, sequence: int) -> str:
    return "%s-第%d期.html" % (date_str, int(sequence))


def root(value: Optional[Path] = None) -> Path:
    return Path(value) if value is not None else SKILL_ROOT


def version(base: Optional[Path] = None) -> str:
    try:
        return (root(base) / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"


def config_path(base: Optional[Path] = None) -> Path:
    return root(base) / CONFIG_NAME


def database_dir(base: Optional[Path] = None) -> Path:
    return root(base) / DATABASE_NAME


def hot_dir(base: Optional[Path] = None) -> Path:
    return database_dir(base) / HOT_DIR_NAME


def up_dir(base: Optional[Path] = None) -> Path:
    return database_dir(base) / UP_DIR_NAME


def rss_dir(base: Optional[Path] = None) -> Path:
    return database_dir(base) / RSS_DIR_NAME


def covers_dir(base: Optional[Path] = None) -> Path:
    return database_dir(base) / COVERS_DIR_NAME


def state_path(base: Optional[Path] = None) -> Path:
    return database_dir(base) / STATE_NAME


def staging_dir(base: Optional[Path] = None) -> Path:
    return database_dir(base) / STAGING_DIR_NAME


def result_dir(base: Optional[Path] = None) -> Path:
    return root(base) / RESULT_NAME


def template_dir(base: Optional[Path] = None) -> Path:
    return root(base) / TEMPLATE_DIR_NAME


def references_dir(base: Optional[Path] = None) -> Path:
    return root(base) / REFERENCES_DIR_NAME


def schemas_dir(base: Optional[Path] = None) -> Path:
    return root(base) / SCHEMAS_DIR_NAME


def lock_path(base: Optional[Path] = None) -> Path:
    return root(base) / LOCK_NAME


def ensure_dirs(base: Optional[Path] = None) -> Dict[str, Path]:
    created = {}
    for name, path in (
        ("database", database_dir(base)),
        ("hot", hot_dir(base)),
        ("up", up_dir(base)),
        ("rss", rss_dir(base)),
        ("covers", covers_dir(base)),
        ("staging", staging_dir(base)),
        ("result", result_dir(base)),
    ):
        path.mkdir(parents=True, exist_ok=True)
        created[name] = path
    return created


def is_within(parent: Path, candidate: Path) -> bool:
    try:
        parent_s = os.path.realpath(str(parent))
        candidate_s = os.path.realpath(str(candidate))
        return os.path.commonpath([parent_s, candidate_s]) == parent_s
    except (ValueError, OSError):
        return False


def safe_component(value: Any, limit: int = 120) -> str:
    raw = str(value if value is not None else "")
    if raw != raw.strip():
        raise PathError("名称不合法：首尾不能有空白")
    text = raw
    if not text or len(text) > limit:
        raise PathError("名称不合法：长度为空或超过 %d" % limit)
    if text in (".", ".."):
        raise PathError("名称不合法：不能是 . 或 ..")
    if _UNSAFE_CHARS.search(text):
        raise PathError("名称不合法：包含路径分隔符或控制字符")
    if text != text.rstrip(". "):
        raise PathError("名称不合法：不能以点或空格结尾")
    if text.split(".", 1)[0].lower() in _RESERVED_WINDOWS:
        raise PathError("名称不合法：是系统保留名")
    return text


def validate_date_name(value: Any) -> str:
    text = str(value if value is not None else "")
    if text != text.strip():
        raise PathError("日期不能有首尾空白")
    if not DATE_NAME_RE.match(text):
        raise PathError("日期目录必须是 YYYY-MM-DD：%s" % text[:40])
    from datetime import datetime

    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise PathError("日期不存在：%s" % text) from exc
    return text


def validate_snapshot_name(value: Any) -> str:
    text = str(value if value is not None else "")
    if not SNAPSHOT_NAME_RE.match(text):
        raise PathError("快照文件名必须是 NNN.json：%s" % text[:40])
    return text


def validate_run_id(value: Any) -> str:
    text = str(value if value is not None else "")
    if not RUN_ID_RE.match(text):
        raise PathError("run_id 不合法：%s" % text[:60])
    return text


def validate_media_file_name(value: Any) -> str:
    text = str(value if value is not None else "")
    if not MEDIA_FILE_RE.match(text):
        raise PathError("媒体文件名不合法：%s" % text[:60])
    return text


def validate_snapshot_rel_path(rel: Any) -> str:
    """快照相对路径：database/ 内的 POSIX 相对路径，拒绝穿越与盘符。"""
    text = str(rel if rel is not None else "")
    if not text or text.startswith("/") or "\\" in text or "\x00" in text or ":" in text.split("/")[0]:
        raise PathError("快照路径不合法：%s" % text[:60])
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise PathError("快照路径不合法：%s" % text[:60])
    if len(parts) < 3 or parts[0] != DATABASE_NAME:
        raise PathError("快照路径深度不合法：%s" % text[:60])
    top = parts[1]
    if top == HOT_DIR_NAME:
        # 热榜没有二级主体目录：database/热榜/<date>/<NNN>.json
        if len(parts) != 4:
            raise PathError("热榜快照路径不合法：%s" % text[:60])
        date_dir, name = parts[2], parts[3]
    else:
        if len(parts) != 5:
            raise PathError("快照路径深度不合法：%s" % text[:60])
        subject, date_dir, name = parts[2], parts[3], parts[4]
        if top == UP_DIR_NAME:
            if not subject.isdigit():
                raise PathError("B 站快照目录必须是 UID：%s" % text[:60])
        elif top == RSS_DIR_NAME:
            safe_component(subject)
        else:
            raise PathError("快照顶层目录不合法：%s" % text[:60])
    validate_date_name(date_dir)
    validate_snapshot_name(name)
    return text


def validate_cover_rel_path(rel: Any) -> str:
    text = str(rel if rel is not None else "")
    if not text.startswith("covers/"):
        raise PathError("媒体路径必须位于 covers/ 下：%s" % text[:60])
    name = text[len("covers/"):]
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise PathError("媒体路径不合法：%s" % text[:60])
    if name != "_urls.json":
        validate_media_file_name(name)
    return text