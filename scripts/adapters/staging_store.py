"""staging 存储适配器：每次运行的中间产物（meta/web/diff/batch/commit/media）隔离存放。"""
from __future__ import annotations

import json
import secrets
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from adapters import atomic_fs
from adapters import schema_jsonschema as schemas
from domain.errors import IoError, RunExpiredError, SchemaError, UsageError
from shared import constants as C
from shared import paths

STAGE_FILES = {
    "meta": ("meta.json", "staging-run"),
    "web": ("web.json", "web-read"),
    "diff": ("diff.json", "diff"),
    "batch": ("batch.json", "media-batch"),
    "commit": ("commit.json", "commit-journal"),
}
MEDIA_DIR_NAME = "media"


class StagingStore:
    def __init__(self, base: Optional[Path] = None):
        self.base = paths.root(base)

    def staging_root(self) -> Path:
        return paths.staging_dir(self.base)

    def _validate(self, run_id: str) -> str:
        try:
            return paths.validate_run_id(run_id)
        except paths.PathError as exc:
            raise UsageError("run_id 不合法：%s" % str(run_id)[:60]) from exc

    def run_dir(self, run_id: str) -> Path:
        clean = self._validate(run_id)
        path = self.staging_root() / clean
        if not path.is_dir() or path.is_symlink() or not paths.is_within(self.staging_root(), path):
            raise RunExpiredError("run 不存在或已被清理：%s" % clean)
        return path

    def exists(self, run_id: str) -> bool:
        try:
            clean = paths.validate_run_id(run_id)
        except paths.PathError:
            return False
        path = self.staging_root() / clean
        return path.is_dir() and not path.is_symlink()

    def new_run(self, clock: Any, *, create: bool = True) -> str:
        root = self.staging_root()
        if create:
            root.mkdir(parents=True, exist_ok=True)
        stamp = clock.now().strftime("%Y%m%d-%H%M%S")
        for _ in range(8):
            run_id = "%s-%s" % (stamp, secrets.token_hex(4))
            path = root / run_id
            if not create:
                if not path.exists():
                    return run_id
                continue
            try:
                path.mkdir(parents=False, exist_ok=False)
                (path / MEDIA_DIR_NAME).mkdir(exist_ok=True)
                return run_id
            except FileExistsError:
                continue
        raise IoError("无法分配 staging 目录，请稍后重试")

    def _file(self, run_id: str, kind: str) -> Path:
        name = STAGE_FILES[kind][0]
        path = self.run_dir(run_id) / name
        if not paths.is_within(self.run_dir(run_id), path):
            raise IoError("staging 路径越界")
        return path

    def write_stage(self, run_id: str, kind: str, data: Dict[str, Any]) -> Path:
        _name, schema = STAGE_FILES[kind]
        schemas.validate(schema, data, self.base)
        return atomic_fs.atomic_write_json(self._file(run_id, kind), data)

    def read_stage(self, run_id: str, kind: str) -> Dict[str, Any]:
        _name, schema = STAGE_FILES[kind]
        path = self._file(run_id, kind)
        if not path.is_file():
            raise UsageError("run %s 缺少 %s，请先执行对应步骤" % (run_id, STAGE_FILES[kind][0]))
        try:
            data = atomic_fs.read_json(path, max_bytes=8 * 1024 * 1024)
        except IoError as exc:
            raise SchemaError("staging 文件无法读取：%s（%s）" % (path.name, exc)) from exc
        schemas.validate(schema, data, self.base)
        if data.get("run_id") != run_id:
            raise SchemaError("staging 文件 run_id 不匹配：%s" % path.name)
        return data

    def write_meta(self, run_id: str, data: Dict[str, Any]) -> Path:
        return self.write_stage(run_id, "meta", data)

    def read_meta(self, run_id: str) -> Dict[str, Any]:
        return self.read_stage(run_id, "meta")

    def write_web(self, run_id: str, data: Dict[str, Any]) -> Path:
        return self.write_stage(run_id, "web", data)

    def read_web(self, run_id: str) -> Dict[str, Any]:
        return self.read_stage(run_id, "web")

    def write_diff(self, run_id: str, data: Dict[str, Any]) -> Path:
        return self.write_stage(run_id, "diff", data)

    def read_diff(self, run_id: str) -> Dict[str, Any]:
        return self.read_stage(run_id, "diff")

    def write_batch(self, run_id: str, data: Dict[str, Any]) -> Path:
        return self.write_stage(run_id, "batch", data)

    def read_batch(self, run_id: str) -> Dict[str, Any]:
        return self.read_stage(run_id, "batch")

    def write_commit(self, run_id: str, data: Dict[str, Any]) -> Path:
        return self.write_stage(run_id, "commit", data)

    def read_commit(self, run_id: str) -> Dict[str, Any]:
        return self.read_stage(run_id, "commit")

    def has_commit(self, run_id: str) -> bool:
        try:
            return self._file(run_id, "commit").is_file()
        except Exception:
            return False

    def has_stage(self, run_id: str, kind: str) -> bool:
        try:
            return self._file(run_id, kind).is_file()
        except Exception:
            return False

    # ---------- media ----------
    def _media_name_ok(self, name: str) -> bool:
        return name == "_urls.json" or bool(paths.MEDIA_FILE_RE.match(str(name or "")))

    def media_dir(self, run_id: str) -> Path:
        path = self.run_dir(run_id) / MEDIA_DIR_NAME
        if path.is_symlink():
            raise IoError("staging media 目录不合法")
        path.mkdir(exist_ok=True)
        return path

    def write_media(self, run_id: str, name: str, data: bytes) -> Path:
        if not self._media_name_ok(name):
            raise UsageError("媒体文件名不合法：%s" % str(name)[:60])
        folder = self.media_dir(run_id)
        target = folder / name
        if not paths.is_within(folder, target):
            raise IoError("媒体路径越界")
        return atomic_fs.atomic_write_bytes(target, data)

    def read_media(self, run_id: str, name: str) -> bytes:
        if not self._media_name_ok(name):
            raise UsageError("媒体文件名不合法：%s" % str(name)[:60])
        folder = self.media_dir(run_id)
        target = folder / name
        if not target.is_file() or target.is_symlink():
            raise IoError("staging 媒体缺失：%s" % name)
        try:
            return target.read_bytes()
        except OSError as exc:
            raise IoError("staging 媒体无法读取：%s（%s）" % (name, exc)) from exc

    def has_media(self, run_id: str, name: str) -> bool:
        try:
            target = self.media_dir(run_id) / name
            return target.is_file() and not target.is_symlink()
        except Exception:
            return False

    # ---------- staged snapshot payloads (content-addressed by sha256) ----------
    SNAPSHOT_DIR_NAME = "snapshots"

    def _snapshot_sha_ok(self, sha: str) -> bool:
        text = str(sha or "")
        return len(text) == 64 and all(ch in "0123456789abcdef" for ch in text)

    def write_staged_snapshot(self, run_id: str, sha: str, data: bytes) -> Path:
        if not self._snapshot_sha_ok(sha):
            raise UsageError("快照摘要不合法")
        folder = self.run_dir(run_id) / self.SNAPSHOT_DIR_NAME
        if folder.is_symlink():
            raise IoError("staging snapshots 目录不合法")
        folder.mkdir(exist_ok=True)
        target = folder / ("%s.json" % sha)
        if not paths.is_within(folder, target):
            raise IoError("快照路径越界")
        return atomic_fs.atomic_write_bytes(target, data)

    def read_staged_snapshot(self, run_id: str, sha: str) -> bytes:
        if not self._snapshot_sha_ok(sha):
            raise UsageError("快照摘要不合法")
        target = self.run_dir(run_id) / self.SNAPSHOT_DIR_NAME / ("%s.json" % sha)
        if not target.is_file() or target.is_symlink():
            raise IoError("staging 快照缺失：%s" % sha[:12])
        try:
            return target.read_bytes()
        except OSError as exc:
            raise IoError("staging 快照无法读取：%s" % exc) from exc

    def has_staged_snapshot(self, run_id: str, sha: str) -> bool:
        try:
            target = self.run_dir(run_id) / self.SNAPSHOT_DIR_NAME / ("%s.json" % sha)
            return target.is_file() and not target.is_symlink()
        except Exception:
            return False

    # ---------- lifecycle ----------
    def list_runs(self) -> List[str]:
        root = self.staging_root()
        if not root.exists():
            return []
        found: List[str] = []
        for child in root.iterdir():
            if child.is_dir() and not child.is_symlink() and paths.RUN_ID_RE.match(child.name):
                found.append(child.name)
        return sorted(found)

    def created_at(self, run_id: str) -> str:
        path = self.run_dir(run_id) / "meta.json"
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            created = str(data.get("created_at") or "")
            if created:
                return created
        except Exception:
            pass
        try:
            from datetime import datetime

            stat = self.run_dir(run_id).stat()
            return datetime.fromtimestamp(stat.st_mtime).astimezone().replace(microsecond=0).isoformat()
        except OSError:
            return ""

    def age_seconds(self, run_id: str, clock: Any) -> float:
        from shared.time import parse_iso_strict, TimeError

        try:
            created = parse_iso_strict(self.created_at(run_id))
        except TimeError as exc:
            raise SchemaError("run %s 的创建时间无法解析，拒绝按新 run 处理" % run_id) from exc
        return max(0.0, clock.now().timestamp() - created.timestamp())

    def cleanup_expired_detailed(self, clock: Any, ttl_seconds: int = C.STAGING_TTL_SECONDS, dry_run: bool = False) -> Dict[str, List[str]]:
        result: Dict[str, List[str]] = {"removed": [], "protected": [], "failed": []}
        for run_id in self.list_runs():
            try:
                age = self.age_seconds(run_id, clock)
            except (RunExpiredError, SchemaError):
                result["protected"].append(run_id)
                continue
            if age < ttl_seconds:
                continue
            # 过期只阻断普通续用；未完成 journal 必须留给 update 恢复。
            if self.has_commit(run_id):
                try:
                    phase = self.read_commit(run_id).get("phase")
                except Exception:
                    result["protected"].append(run_id)
                    continue
                if phase != "committed":
                    result["protected"].append(run_id)
                    continue
            target = self.staging_root() / run_id
            if dry_run:
                result["removed"].append(run_id)
                continue
            if not paths.is_within(self.staging_root(), target):
                result["failed"].append(run_id)
                continue
            shutil.rmtree(str(target), ignore_errors=True)
            if target.exists():
                result["failed"].append(run_id)
            else:
                result["removed"].append(run_id)
        return result

    def cleanup_expired(self, clock: Any, ttl_seconds: int = C.STAGING_TTL_SECONDS, dry_run: bool = False) -> List[str]:
        return self.cleanup_expired_detailed(clock, ttl_seconds=ttl_seconds, dry_run=dry_run)["removed"]

    def remove(self, run_id: str) -> bool:
        clean = self._validate(run_id)
        target = self.staging_root() / clean
        if not target.is_dir() or not paths.is_within(self.staging_root(), target):
            return False
        shutil.rmtree(str(target), ignore_errors=True)
        return True