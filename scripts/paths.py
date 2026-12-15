import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

SKILL_ROOT = Path(__file__).resolve().parent.parent

LOCK_NAME = ".dailybrief.lock"
CONFIG_NAME = "config.json"
DATABASE_NAME = "database"
RESULT_NAME = "result"
HOT_DIR_NAME = "热榜"
UP_DIR_NAME = "up主"
RSS_DIR_NAME = "rss"
COVERS_DIR_NAME = "covers"
STATE_NAME = "_state.json"

DATE_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SNAPSHOT_NAME_RE = re.compile(r"^\d{3}\.json$")
ISSUE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-第(\d+)期\.html$")


def issue_file_name(date_str: str, sequence: int) -> str:
    """单文件交付的命名规则：日期 + 当日第几期，一眼可辨。"""
    return "%s-第%d期.html" % (date_str, int(sequence))

_UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED_WINDOWS = frozenset(
    ["con", "prn", "aux", "nul"]
    + ["com%d" % index for index in range(1, 10)]
    + ["lpt%d" % index for index in range(1, 10)]
)

class PathError(ValueError):
    pass

class LockTimeout(RuntimeError):
    pass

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

def result_dir(base: Optional[Path] = None) -> Path:
    return root(base) / RESULT_NAME

def template_dir(base: Optional[Path] = None) -> Path:
    return root(base) / "assets" / "template"

def references_dir(base: Optional[Path] = None) -> Path:
    return root(base) / "references"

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

def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> Path:
    return atomic_write_bytes(path, text.encode(encoding))

def atomic_write_bytes(path: Path, data: bytes) -> Path:
    path = Path(path).absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle_fd, tmp_name = tempfile.mkstemp(prefix=".%s." % path.name, dir=str(path.parent))
    try:
        with os.fdopen(handle_fd, "wb") as handle:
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

def read_json(path: Path, default: Optional[Dict[str, Any]] = None, max_bytes: int = 4 * 1024 * 1024) -> Dict[str, Any]:
    path = Path(path)
    if not path.exists():
        return default if default is not None else {}
    if path.stat().st_size > max_bytes:
        raise PathError("JSON 文件过大：%s" % path.name)
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except ValueError as exc:
        raise PathError("JSON 无法解析：%s（%s）" % (path.name, exc)) from exc
    if not isinstance(data, dict):
        raise PathError("JSON 顶层必须是对象：%s" % path.name)
    return data

def write_json(path: Path, data: Dict[str, Any]) -> Path:
    return atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")

class FileLock:

    def __init__(self, path: Optional[Path] = None, timeout: float = 20.0):
        self.path = Path(path) if path is not None else lock_path()
        self.timeout = float(timeout)
        self._handle = None

    def acquire(self, timeout: Optional[float] = None) -> "FileLock":
        wait = self.timeout if timeout is None else float(timeout)
        deadline = time.monotonic() + max(0.0, wait)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(str(self.path), "a+b")
        try:
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
        except OSError:
            pass
        while True:
            try:
                _lock_handle(handle)
                self._handle = handle
                return self
            except OSError:
                if time.monotonic() >= deadline:
                    try:
                        handle.close()
                    except OSError:
                        pass
                    raise LockTimeout("另一个任务正在运行，请稍后再试")
                time.sleep(0.05)

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            _unlock_handle(handle)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.release()
        return False

def _lock_handle(handle) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

def _unlock_handle(handle) -> None:
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
