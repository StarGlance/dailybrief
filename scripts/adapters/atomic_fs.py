"""原子文件读写（临时文件 + fsync + os.replace）与哈希工具。"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from domain.errors import IoError


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    target = Path(path).absolute()
    target.parent.mkdir(parents=True, exist_ok=True)
    handle_fd, tmp_name = tempfile.mkstemp(prefix=".%s." % target.name, suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(handle_fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, str(target))
        try:
            dir_fd = os.open(str(target.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return target


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> Path:
    return atomic_write_bytes(path, text.encode(encoding))


def dumps_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def atomic_write_json(path: Path, data: Any) -> Path:
    return atomic_write_text(path, dumps_json(data))


def read_json(path: Path, default: Optional[Dict[str, Any]] = None, max_bytes: int = 4 * 1024 * 1024) -> Dict[str, Any]:
    target = Path(path)
    if not target.exists():
        return dict(default) if default is not None else {}
    try:
        size = target.stat().st_size
    except OSError as exc:
        raise IoError("文件无法访问：%s（%s）" % (target.name, exc)) from exc
    if size > max_bytes:
        raise IoError("JSON 文件过大：%s" % target.name)
    try:
        with target.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (ValueError, UnicodeDecodeError) as exc:
        raise IoError("JSON 无法解析：%s（%s）" % (target.name, exc)) from exc
    except OSError as exc:
        raise IoError("文件无法读取：%s（%s）" % (target.name, exc)) from exc
    if not isinstance(data, dict):
        raise IoError("JSON 顶层必须是对象：%s" % target.name)
    return data


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()