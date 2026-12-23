"""JSON 仓储适配器：config / state / 快照 / 封面 / 结果页（组合原子写与 schema 校验）。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from adapters import atomic_fs
from adapters import schema_jsonschema as schemas
from domain import config_rules as rules
from domain import snapshot_rules, state as state_rules
from domain.errors import ConfigError, DatabaseError, IoError
from domain.identity import normalize_url
from domain.models import safe_url
from shared import paths
from shared.time import parse_iso_strict, TimeError

SNAPSHOT_MAX_BYTES = 4 * 1024 * 1024
URL_CACHE_NAME = "_urls.json"


class JsonRepository:
    """实现 ConfigRepository / StateRepository / SnapshotRepository / IssueRepository。"""

    def __init__(self, base: Optional[Path] = None):
        self.base = paths.root(base)
        self._baseline_cache: Dict[str, Tuple[int, int, int, str]] = {}

    # ---------- config ----------
    def config_exists(self) -> bool:
        return paths.config_path(self.base).exists()

    def load(self) -> Dict[str, Any]:
        path = paths.config_path(self.base)
        if not path.exists():
            return rules.default_config()
        try:
            raw = atomic_fs.read_json(path, max_bytes=1024 * 1024)
        except IoError as exc:
            raise ConfigError("config.json 无法读取：%s" % exc) from exc
        try:
            schemas.validate("config", raw, self.base)
        except Exception as exc:
            raise ConfigError(str(exc)) from exc
        return rules.validate_config(raw)

    def save(self, config: Dict[str, Any]) -> None:
        clean = rules.validate_config(config)
        schemas.validate("config", clean, self.base)
        atomic_fs.atomic_write_json(paths.config_path(self.base), clean)

    # ---------- state ----------
    def read_state(self) -> Dict[str, Any]:
        path = paths.state_path(self.base)
        if not path.exists():
            return {}
        try:
            data = atomic_fs.read_json(path, max_bytes=1024 * 1024)
            schemas.validate("state", data, self.base)
            return state_rules.validate_state(data)
        except Exception:
            return {}

    def load_state_checked(self) -> Dict[str, Any]:
        path = paths.state_path(self.base)
        if not path.exists():
            return state_rules.default_state()
        try:
            data = atomic_fs.read_json(path, max_bytes=1024 * 1024)
        except IoError as exc:
            raise DatabaseError("_state.json 无法读取：%s" % exc) from exc
        try:
            schemas.validate("state", data, self.base)
            return state_rules.validate_state(data)
        except Exception as exc:
            raise DatabaseError(str(exc)) from exc

    def save_state(self, state: Dict[str, Any]) -> None:
        clean = state_rules.validate_state(state)
        schemas.validate("state", clean, self.base)
        atomic_fs.atomic_write_json(paths.state_path(self.base), clean)

    # ---------- snapshots ----------
    def subject_root(self, source: str, key: str) -> Path:
        if source == "douyin_hot":
            return paths.hot_dir(self.base)
        if source == "bilibili":
            return paths.up_dir(self.base) / paths.safe_component(key.split(":", 1)[-1], 40)
        if source == "rss":
            return paths.rss_dir(self.base) / paths.safe_component(key.split(":", 1)[-1], 90)
        raise DatabaseError("未知来源：%s" % source)

    def snapshot_abs(self, rel: str) -> Path:
        clean = paths.validate_snapshot_rel_path(rel)
        target = (self.base / clean).resolve()
        if not paths.is_within(paths.database_dir(self.base), target):
            raise DatabaseError("快照路径越界：%s" % rel)
        return target

    def _rel_of(self, path: Path) -> str:
        return str(path.relative_to(self.base)).replace("\\", "/")

    def _meta(self, source: str, key: str, date_str: str, path: Path, subject_name: str = "") -> Dict[str, Any]:
        return {
            "source": source,
            "key": key,
            "date": date_str,
            "sequence": path.stem,
            "path": self._rel_of(path),
            "subject_name": subject_name,
        }

    def _subject_dirs(self):
        yield ("douyin_hot", "hot", "", paths.hot_dir(self.base))
        for source, top in (("bilibili", paths.up_dir(self.base)), ("rss", paths.rss_dir(self.base))):
            if not top.exists():
                continue
            for subject in sorted(top.iterdir(), key=lambda item: item.name):
                if not subject.is_dir() or subject.is_symlink():
                    continue
                yield (source, "%s:%s" % (source, subject.name), subject.name, subject)

    def _date_dirs(self, subject: Path) -> List[Path]:
        if not subject.exists() or not subject.is_dir():
            return []
        found: List[Path] = []
        for child in subject.iterdir():
            if child.is_symlink() or not child.is_dir():
                continue
            try:
                paths.validate_date_name(child.name)
            except paths.PathError:
                continue
            found.append(child)
        return sorted(found, key=lambda item: item.name)

    def _list_files(self, folder: Path) -> List[Path]:
        if not folder.exists() or not folder.is_dir():
            return []
        found = []
        for path in folder.iterdir():
            if not path.is_file() or path.is_symlink():
                continue
            try:
                paths.validate_snapshot_name(path.name)
            except paths.PathError:
                continue
            found.append(path)
        return sorted(found, key=lambda item: item.name)

    def scan_snapshots(self) -> List[Dict[str, Any]]:
        found: List[Dict[str, Any]] = []
        for source, key, subject_name, subject in self._subject_dirs():
            if not key:
                continue
            for date_dir in self._date_dirs(subject):
                for path in self._list_files(date_dir):
                    found.append(self._meta(source, key, date_dir.name, path, subject_name))
        found.sort(key=lambda row: (row["date"], row["sequence"]))
        return found

    def _read_snapshot(self, path: Path) -> Dict[str, Any]:
        try:
            data = atomic_fs.read_json(path, max_bytes=SNAPSHOT_MAX_BYTES)
        except IoError as exc:
            raise DatabaseError("快照无法读取：%s（%s）" % (path.name, exc)) from exc
        try:
            schemas.validate("snapshot", data, self.base)
            snapshot_rules.validate_snapshot(data)
        except Exception as exc:
            raise DatabaseError("快照格式不合法：%s（%s）" % (path.name, exc)) from exc
        return data

    def load_snapshot(self, rel: str, cache: Optional[Dict[Any, Any]] = None) -> Dict[str, Any]:
        path = self.snapshot_abs(rel)
        if cache is None:
            return self._read_snapshot(path)
        try:
            stat = path.stat()
        except OSError:
            return self._read_snapshot(path)
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        if key not in cache:
            cache[key] = self._read_snapshot(path)
        return cache[key]

    def list_snapshot_names(self, source: str, key: str, date_str: str) -> List[str]:
        folder = self.subject_root(source, key) / paths.validate_date_name(date_str)
        return [path.name for path in self._list_files(folder)]

    def last_snapshot_for_date(self, source: str, key: str, date_str: str) -> Tuple[List[str], Optional[Dict[str, Any]]]:
        names = self.list_snapshot_names(source, key, date_str)
        if not names:
            return names, None
        rel = paths.validate_snapshot_rel_path(self._rel_of(self.subject_root(source, key) / date_str / names[-1]))
        try:
            return names, self.load_snapshot(rel)
        except DatabaseError:
            return names, {}

    def subject_snapshots(self, source: str, key: str) -> List[Dict[str, Any]]:
        subject = self.subject_root(source, key)
        rows: List[Dict[str, Any]] = []
        for date_dir in self._date_dirs(subject):
            for path in self._list_files(date_dir):
                rows.append(self._meta(source, key, date_dir.name, path))
        return rows

    def snapshot_index(self) -> Dict[Tuple[str, str], List[Dict[str, Any]]]:
        index: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for row in self.scan_snapshots():
            index.setdefault((str(row["source"]), str(row["key"])), []).append(row)
        return index

    def _rows_for(self, source: str, key: str, index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]] = None) -> List[Dict[str, Any]]:
        if index is None:
            return self.subject_snapshots(source, key)
        return list(index.get((source, key), []))

    def latest_snapshot(self, source: str, key: str, on_or_before: Optional[str] = None, cache: Optional[Dict[Any, Any]] = None, index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]] = None) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        rows = self._rows_for(source, key, index)
        if on_or_before:
            rows = [row for row in rows if row["date"] <= str(on_or_before)]
        if not rows:
            return None
        meta = rows[-1]
        return (meta, self.load_snapshot(meta["path"], cache))

    def history_keys(self, source: str, key: str, before_ts: str, exclude: Optional[str] = None, cache: Optional[Dict[Any, Any]] = None, index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]] = None) -> Tuple[set, set]:
        try:
            cutoff = parse_iso_strict(before_ts).timestamp()
        except TimeError:
            return (set(), set())
        ids = set()
        urls = set()
        for row in self._rows_for(source, key, index):
            if exclude is not None and row["path"] == exclude:
                continue
            try:
                data = self.load_snapshot(row["path"], cache)
            except DatabaseError:
                continue
            try:
                stamp = parse_iso_strict(str(data.get("fetched_at") or "")).timestamp()
            except TimeError:
                stamp = 0.0
            if stamp >= cutoff:
                continue
            for raw in data.get("items") or []:
                if not isinstance(raw, dict):
                    continue
                ids.add(str(raw.get("id") or ""))
                url = safe_url(raw.get("url") or "")
                if url:
                    urls.add(normalize_url(url))
        return (ids, urls)

    def covers_dir(self) -> Path:
        return paths.covers_dir(self.base)

    def cover_abs(self, name: str) -> Path:
        rel = paths.validate_cover_rel_path("covers/%s" % name)
        target = (self.base / "database" / rel).resolve()
        if not paths.is_within(self.covers_dir(), target):
            raise DatabaseError("封面路径越界：%s" % name)
        return target

    def read_cover(self, name: str) -> Optional[bytes]:
        if not name or name.startswith("_"):
            return None
        try:
            path = self.cover_abs(name)
        except (paths.PathError, DatabaseError):
            return None
        if not path.is_file() or path.is_symlink():
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def has_cover(self, name: str) -> bool:
        if not name or name.startswith("_"):
            return False
        try:
            path = self.cover_abs(name)
        except (paths.PathError, DatabaseError):
            return False
        return path.is_file() and not path.is_symlink()

    def inspect_cover(self, name: str) -> Optional[Tuple[int, bytes]]:
        """缓存命中只读 stat 与 16 字节魔数，不为存在性检查读取整图。"""
        if not self.has_cover(name):
            return None
        try:
            path = self.cover_abs(name)
            size = path.stat().st_size
            with path.open("rb") as handle:
                return size, handle.read(16)
        except OSError:
            return None

    def referenced_covers(self, cache: Optional[Dict[Any, Any]] = None) -> set:
        used = set()
        for row in self.scan_snapshots():
            try:
                data = self.load_snapshot(row["path"], cache)
            except DatabaseError:
                continue
            for item in data.get("items") or []:
                cover = str((item or {}).get("cover_file") or "").strip()
                if cover:
                    used.add(Path(cover).name)
            avatar = snapshot_rules.avatar_file_of(data)
            if avatar:
                used.add(Path(avatar).name)
        return used

    def read_url_cache(self) -> Dict[str, str]:
        path = self.covers_dir() / URL_CACHE_NAME
        if not path.is_file() or path.is_symlink():
            return {}
        try:
            data = atomic_fs.read_json(path, max_bytes=1024 * 1024)
            schemas.validate("cache", data, self.base)
        except Exception:
            return {}
        urls = data.get("urls")
        if not isinstance(urls, dict):
            return {}
        return {str(key): str(value) for key, value in urls.items() if isinstance(key, str) and isinstance(value, str)}

    def _baseline_file_hash(self, path: Path, seen: set) -> str:
        key = str(path)
        try:
            stat = path.stat()
            parent_stat = path.parent.stat()
        except OSError:
            self._baseline_cache.pop(key, None)
            return "missing"
        signature = (stat.st_size, stat.st_mtime_ns, parent_stat.st_mtime_ns)
        cached = self._baseline_cache.get(key)
        if cached is not None and cached[:3] == signature:
            file_hash = cached[3]
        else:
            try:
                file_hash = atomic_fs.sha256_file(path)
            except OSError:
                self._baseline_cache.pop(key, None)
                return "missing"
            self._baseline_cache[key] = (signature[0], signature[1], signature[2], file_hash)
        seen.add(key)
        return file_hash

    def store_baseline(self) -> str:
        import hashlib

        digest = hashlib.sha256()
        seen: set = set()
        for row in self.scan_snapshots():
            path = self.base / row["path"]
            file_hash = self._baseline_file_hash(path, seen)
            digest.update(("%s:%s\n" % (row["path"], file_hash)).encode("utf-8"))
        state_file = paths.state_path(self.base)
        if state_file.is_file():
            digest.update(("state:%s\n" % self._baseline_file_hash(state_file, seen)).encode("utf-8"))
        for key in list(self._baseline_cache):
            if key not in seen:
                self._baseline_cache.pop(key, None)
        return digest.hexdigest()

    # ---------- low-level writes used by commit journal / tests ----------
    def write_snapshot_rel(self, rel: str, payload: Dict[str, Any]) -> Path:
        return self.write_snapshot_bytes(rel, atomic_fs.dumps_json(payload).encode("utf-8"))

    def write_snapshot_bytes(self, rel: str, data: bytes) -> Path:
        """校验后原样原子写入，避免 journal 已哈希字节被二次序列化改变。"""
        target = self.snapshot_abs(rel)
        try:
            payload = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise DatabaseError("快照 JSON 无法解析：%s" % rel) from exc
        schemas.validate("snapshot", payload, self.base)
        return atomic_fs.atomic_write_bytes(target, data)

    def write_media(self, name: str, data: bytes) -> Path:
        path = self.cover_abs(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        return atomic_fs.atomic_write_bytes(path, data)

    def write_url_cache(self, urls: Dict[str, str]) -> Path:
        path = self.covers_dir() / URL_CACHE_NAME
        payload = {"schema_version": 1, "urls": {str(k): str(v) for k, v in sorted(urls.items())}}
        schemas.validate("cache", payload, self.base)
        return atomic_fs.atomic_write_json(path, payload)

    def delete_cover(self, name: str) -> bool:
        try:
            path = self.cover_abs(name)
        except (paths.PathError, DatabaseError):
            return False
        if not path.is_file() or path.is_symlink():
            return False
        path.unlink()
        return True

    def prune_date_dirs(self, keep_from: str, dry_run: bool = False) -> Dict[str, Any]:
        removed: List[str] = []
        failed: List[Dict[str, str]] = []
        database_root = paths.database_dir(self.base)
        for _source, _key, _name, subject in self._subject_dirs():
            for date_dir in self._date_dirs(subject):
                if date_dir.name >= keep_from:
                    continue
                if not paths.is_within(database_root, date_dir):
                    continue
                rel = self._rel_of(date_dir)
                if dry_run:
                    removed.append(rel)
                    continue
                try:
                    shutil.rmtree(str(date_dir))
                except OSError as exc:
                    failed.append({"path": rel, "error": str(exc)})
                    continue
                removed.append(rel)
        return {"keep_from": keep_from, "removed": removed, "failed": failed, "dry_run": dry_run}

    def gc_covers(self, dry_run: bool = False, cache: Optional[Dict[Any, Any]] = None) -> Dict[str, Any]:
        folder = self.covers_dir()
        if not folder.exists():
            return {"removed": [], "failed": [], "dry_run": dry_run}
        active = self.referenced_covers(cache)
        removed: List[str] = []
        failed: List[str] = []
        for path in sorted(folder.iterdir(), key=lambda item: item.name):
            if not path.is_file() or path.is_symlink():
                continue
            if path.name.startswith("_"):
                continue
            if path.name in active:
                continue
            if dry_run:
                removed.append(path.name)
                continue
            try:
                path.unlink()
            except OSError as exc:
                failed.append("%s：%s" % (path.name, exc))
                continue
            removed.append(path.name)
        return {"removed": removed, "failed": failed, "dry_run": dry_run}

    # ---------- result issues ----------
    def result_dir(self) -> Path:
        return paths.result_dir(self.base)

    def result_abs(self, name: str) -> Path:
        text = str(name or "")
        if not text or "/" in text or "\\" in text or text in (".", "..") or any(ord(ch) < 32 for ch in text):
            raise DatabaseError("结果文件名不合法：%s" % text[:60])
        target = (self.result_dir() / text).resolve()
        if not paths.is_within(self.result_dir(), target):
            raise DatabaseError("结果文件越界：%s" % text[:60])
        return target

    def read_result(self, name: str) -> Optional[bytes]:
        try:
            target = self.result_abs(name)
        except DatabaseError:
            return None
        if not target.is_file() or target.is_symlink():
            return None
        try:
            return target.read_bytes()
        except OSError:
            return None

    def publish_result(self, name: str, data: bytes) -> Path:
        target = self.result_abs(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        return atomic_fs.atomic_write_bytes(target, data)

    def issue_files(self) -> List[Tuple[str, int, str]]:
        folder = self.result_dir()
        found: List[Tuple[str, int, str]] = []
        if not folder.exists():
            return found
        for child in folder.iterdir():
            if not child.is_file() or child.is_symlink():
                continue
            match = paths.ISSUE_FILE_RE.match(child.name)
            if not match:
                continue
            found.append((match.group(1), int(match.group(2)), child.name))
        found.sort(key=lambda row: (row[0], row[1]))
        return found

    def newest_issue(self) -> Optional[Tuple[str, int, str]]:
        rows = self.issue_files()
        return rows[-1] if rows else None

    def next_sequence(self, date_str: str) -> int:
        top = 0
        for row in self.issue_files():
            if row[0] == date_str and row[1] > top:
                top = row[1]
        return top + 1

    def prune_results(self, keep_from: str, dry_run: bool = False) -> Dict[str, Any]:
        folder = self.result_dir()
        removed: List[str] = []
        failed: List[Dict[str, str]] = []
        if folder.exists():
            for child in sorted(folder.iterdir(), key=lambda item: item.name):
                if not child.is_file() or child.is_symlink():
                    continue
                match = paths.ISSUE_FILE_RE.match(child.name)
                if not match or match.group(1) >= keep_from:
                    continue
                if not paths.is_within(folder, child):
                    continue
                if dry_run:
                    removed.append(child.name)
                    continue
                try:
                    child.unlink()
                except OSError as exc:
                    failed.append({"path": child.name, "error": str(exc)})
                    continue
                removed.append(child.name)
        return {"keep_from": keep_from, "removed": removed, "failed": failed, "dry_run": dry_run}