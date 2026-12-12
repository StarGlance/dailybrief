"""Self-checks, backup/restore, cleanup, and disk reporting."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from config import (
    SETTINGS_VERSION,
    ConfigError,
    _load_defaults,
    default_to_user,
    identity_warnings,
    load_config,
    save_config,
    settings_version,
    validate_user,
)
from contracts import validate_instance
from paths import (
    ASSETS_DIR,
    PathError,
    backups_dir,
    cache_dir,
    covers_dir,
    ensure_dirs,
    entry_path,
    is_within,
    last_good_settings_path,
    list_snapshots,
    onboarding_path,
    output_root,
    read_json,
    resolve_snapshot,
    settings_path,
    state_dir,
    unique_backup_path,
)
from store import SCHEMA_VERSION, Store
from entry import MENU_VERSION

ARCHIVE_RE = re.compile(r"^信息总结-(\d{4}-\d{2}-\d{2})\.html$")
COVER_TTL = 30 * 24 * 3600
COVER_MAX_BYTES = 300 * 1024 * 1024
BACKUP_MAX = 10
CACHE_TTL = 7 * 24 * 3600
CACHE_MAX_BYTES = 200 * 1024 * 1024


def _check(name: str, ok: bool, detail: str = "") -> Dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail}


def _dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for item in path.rglob("*"):
        if item.is_file() and not item.is_symlink():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def disk_usage(workspace: Path) -> Dict[str, int]:
    return {
        "covers": _dir_size(covers_dir(workspace)),
        "backups": _dir_size(backups_dir(workspace)),
        "archive": _dir_size(output_root(workspace) / "归档"),
        "state": _dir_size(state_dir(workspace)),
        "entry": entry_path(workspace).stat().st_size if entry_path(workspace).exists() else 0,
    }


def _runtime_traces(workspace: Path) -> bool:
    """Evidence that this workspace was used before, scoped to the workspace.

    The default output root lives inside the skill directory and is shared by
    every workspace, so its existence alone proves nothing; only files that
    belong to this workspace (or an output root inside it) count.
    """
    if settings_path(workspace).exists() or last_good_settings_path(workspace).exists():
        return True
    # A bare result/ directory proves nothing (the shipped package has one);
    # only files that this workspace actually produced count.
    root = output_root(workspace)
    if not is_within(workspace, root):
        return False
    if entry_path(workspace).exists():
        return True
    archive = root / "归档"
    return archive.exists() and any(archive.glob("信息总结-*.html"))


def check(
    workspace: Path,
    fix: bool = False,
    deep: bool = False,
    release: bool = False,
) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    if fix:
        ensure_dirs(workspace)
    checks.append(_check("工作区", workspace.exists(), str(workspace)))
    root = output_root(workspace)
    writable = os.access(str(root if root.exists() else root.parent), os.W_OK)
    checks.append(_check("输出目录", writable, str(root)))
    state = state_dir(workspace)
    if state.exists():
        checks.append(_check("运行时目录", True, str(state)))
    elif _runtime_traces(workspace):
        # Used before, state gone: a warning, not a silent re-init.
        checks.append(
            _check(
                "运行时目录",
                False,
                str(state) + "；运行时目录缺失，可能已被删除；如确认重建请 doctor check --fix",
            )
        )
    else:
        checks.append(_check("运行时目录", True, str(state) + "；尚未初始化，首次运行创建"))
    checks.append(_check("模板", (ASSETS_DIR / "template.html").exists(), str(ASSETS_DIR / "template.html")))
    checks.append(_check("设置 schema", (ASSETS_DIR / "schema" / "settings.schema.json").exists(), ""))

    structural_warning = ""
    try:
        config, source, warning = load_config(workspace)
        # Identity gaps are reported by their own check; they are not a broken
        # settings file and must never trigger the reset path below.
        structural_warning = "" if (warning or "").startswith("关注身份不完整") else (warning or "")
        schema_errors = validate_instance(default_to_user(config), "settings.schema.json")
        checks.append(
            _check(
                "设置",
                not structural_warning and not schema_errors,
                "%s%s" % (source, ("；" + structural_warning) if structural_warning else ""),
            )
        )
    except Exception as exc:
        config, source, structural_warning = _load_defaults(), "defaults", str(exc)
        checks.append(_check("设置", False, str(exc)))
    identity_issues = identity_warnings(default_to_user(config))
    checks.append(
        _check(
            "关注身份",
            (not identity_issues) if release else True,
            "；".join(identity_issues[:5]) if identity_issues else "全部关注都有可解析的身份",
        )
    )
    if fix and structural_warning:
        bad = settings_path(workspace)
        if bad.exists():
            try:
                target = unique_backup_path(backups_dir(workspace), "设置", ".json")
                shutil.copy2(str(bad), str(target))
            except (OSError, PathError):
                pass
        try:
            save_config(workspace, _load_defaults())
            checks = [item for item in checks if item["name"] != "设置"]
            checks.append(_check("设置修复", True, "坏文件已备份，已写回默认设置"))
        except Exception as exc:
            checks.append(_check("设置修复", False, str(exc)))
    if fix and not settings_path(workspace).exists():
        try:
            save_config(workspace, _load_defaults())
            checks.append(_check("设置初始化", True, str(settings_path(workspace))))
        except Exception as exc:
            checks.append(_check("设置初始化", False, str(exc)))
    if fix and settings_path(workspace).exists():
        try:
            raw_version = settings_version(workspace)
            if raw_version is not None and raw_version < SETTINGS_VERSION:
                save_config(workspace, config)
                checks.append(
                    _check("设置迁移", True, "version %s → %s" % (raw_version, SETTINGS_VERSION))
                )
        except Exception as exc:
            checks.append(_check("设置迁移", False, str(exc)))

    store = Store(workspace)
    if fix and not store.path.exists():
        try:
            store.init()
        except Exception as exc:
            checks.append(_check("数据库初始化", False, str(exc)))
    elif fix:
        try:
            store.init()
            checks.append(_check("数据库迁移", True, "schema=%s" % store.schema_version()))
        except Exception as exc:
            checks.append(_check("数据库迁移", False, str(exc)))
    if store.path.exists():
        try:
            integrity = store.integrity_check()
            checks.append(_check("数据库完整性", integrity == "ok", integrity))
            checks.append(_check("条目数", True, str(store.count())))
        except Exception as exc:
            checks.append(_check("数据库", False, str(exc)))
    else:
        checks.append(_check("数据库", True, "尚未初始化；首次生成时创建"))

    db_schema = store.schema_version()
    settings_ver = settings_version(workspace)
    menu_ver = None
    state_file = onboarding_path(workspace)
    if state_file.exists():
        try:
            menu_ver = read_json(state_file).get("menu_version")
        except Exception:
            menu_ver = None
    migration_ok = (
        db_schema in (None, SCHEMA_VERSION)
        and settings_ver in (None, SETTINGS_VERSION)
        and menu_ver in (None, MENU_VERSION)
    )
    checks.append(
        _check(
            "迁移状态",
            migration_ok,
            "db=%s settings=%s menu=%s（期望 %s/%s/%s）"
            % (
                "未初始化" if db_schema is None else db_schema,
                "未生成" if settings_ver is None else settings_ver,
                "未看过" if menu_ver is None else menu_ver,
                SCHEMA_VERSION,
                SETTINGS_VERSION,
                MENU_VERSION,
            ),
        )
    )

    version_file = ASSETS_DIR.parent / "VERSION"
    try:
        version_text = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        version_text = ""
    checks.append(_check("版本文件", bool(version_text), version_text or "缺失"))
    manifest = ASSETS_DIR.parent / "manifest.json"
    if manifest.exists():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            files = data.get("files") if isinstance(data.get("files"), list) else []
            bad = []
            for entry in files:
                rel = str((entry or {}).get("path") or "")
                expected = str((entry or {}).get("sha256") or "")
                target = (ASSETS_DIR.parent / rel).resolve()
                if not rel or not expected or not is_within(ASSETS_DIR.parent.resolve(), target) or not target.is_file():
                    bad.append(rel or "?")
                    continue
                if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                    bad.append(rel)
            checks.append(
                _check(
                    "发布清单（生产文件）",
                    data.get("version") == version_text and not bad,
                    (str(manifest) + ("；校验失败：" + "、".join(bad[:5]) if bad else "；%d 个生产文件；发行文件不校验" % len(files))),
                )
            )
        except Exception as exc:
            checks.append(_check("发布清单", False, str(exc)))
    else:
        checks.append(
            _check(
                "发布清单",
                not release,
                "开发态未生成；发布前必须生成" if not release else "发布检查要求 manifest.json",
            )
        )

    if deep:
        checks.append(_check("入口页", entry_path(workspace).exists(), str(entry_path(workspace))))
        checks.append(_check("last-good 设置", last_good_settings_path(workspace).exists(), str(last_good_settings_path(workspace))))
        last_run = store.last_run() if store.path.exists() else None
        checks.append(_check("最近运行", bool(last_run), json.dumps(last_run or {}, ensure_ascii=False)[:200]))
        usage = disk_usage(workspace)
        checks.append(_check("磁盘", True, "封面 %.1f MB · 备份 %.1f MB · 归档 %.1f MB" % (
            usage["covers"] / 1024 / 1024,
            usage["backups"] / 1024 / 1024,
            usage["archive"] / 1024 / 1024,
        )))
    optional = {"最近运行", "入口页", "磁盘"}
    ok = all(item["ok"] for item in checks if item["name"] not in optional)
    return {"ok": ok, "checks": checks, "workspace": str(workspace), "settings_source": source, "disk": disk_usage(workspace)}


def backup(workspace: Path, what: str = "db") -> Dict[str, Any]:
    ensure_dirs(workspace)
    store = Store(workspace)
    result: Dict[str, Any] = {"ok": True, "files": []}
    if what in ("db", "all"):
        store.init()
        result["files"].append(str(store.snapshot()))
    if what in ("config", "all"):
        if settings_path(workspace).exists():
            target = unique_backup_path(backups_dir(workspace), "设置", ".json")
            shutil.copy2(str(settings_path(workspace)), str(target))
            result["files"].append(str(target))
        else:
            result["ok"] = False
            result["error"] = "没有 设置.json 可备份"
    return result


def restore(workspace: Path, snapshot: str = "latest", what: str = "db") -> Dict[str, Any]:
    result: Dict[str, Any] = {"ok": True, "files": []}
    store = Store(workspace)
    if what in ("db", "all"):
        try:
            result["files"].append(str(store.restore(snapshot)))
        except Exception as exc:
            result["ok"] = False
            result["error"] = str(exc)
    if what in ("config", "all"):
        try:
            source = resolve_snapshot(backups_dir(workspace), snapshot, "config")
            data = json.loads(source.read_text(encoding="utf-8"))
            errors = validate_user(data)
            if errors:
                raise ConfigError("；".join(errors[:3]))
            if settings_path(workspace).exists():
                target = unique_backup_path(backups_dir(workspace), "设置", ".json")
                shutil.copy2(str(settings_path(workspace)), str(target))
            shutil.copy2(str(source), str(settings_path(workspace)))
            result["files"].append(str(source))
        except Exception as exc:
            result["ok"] = False
            result["error"] = str(exc)
    return result


def _safe_delete(path: Path, roots: Sequence[Path], dry_run: bool) -> int:
    if path.is_symlink() or not path.is_file():
        return 0
    if not any(is_within(root, path) for root in roots):
        return 0
    if dry_run:
        return 1
    try:
        path.unlink()
        return 1
    except OSError:
        return 0


def cleanup(
    workspace: Path,
    config: Optional[Dict[str, Any]] = None,
    dry_run: bool = True,
    out: Optional[str] = None,
) -> Dict[str, Any]:
    config = config or load_config(workspace)[0]
    content = config.get("content") or {}
    archive_days = max(0, int(content.get("archive_days", 90)))
    retention_days = int(content.get("retention_days", 180))
    now = time.time()
    roots = [output_root(workspace, out), state_dir(workspace)]
    stats: Dict[str, Any] = {"dry_run": dry_run, "archives": 0, "covers": 0, "backups": 0, "runs": 0, "items": 0, "cache": 0}

    if archive_days > 0:
        for path in sorted((output_root(workspace, out) / "归档").glob("信息总结-*.html")):
            match = ARCHIVE_RE.match(path.name)
            if not match:
                continue
            try:
                age = (datetime.now() - datetime.strptime(match.group(1), "%Y-%m-%d")).days
            except ValueError:
                continue
            if age > archive_days:
                stats["archives"] += _safe_delete(path, roots, dry_run)

    covers = []
    if covers_dir(workspace).exists():
        for path in covers_dir(workspace).glob("*"):
            if path.is_file() and not path.is_symlink():
                try:
                    covers.append((path, path.stat().st_mtime, path.stat().st_size))
                except OSError:
                    continue
    covers.sort(key=lambda item: item[1])
    total = sum(item[2] for item in covers)
    for path, mtime, size in covers:
        if now - mtime > COVER_TTL or total > COVER_MAX_BYTES:
            stats["covers"] += _safe_delete(path, roots, dry_run)
            total -= size

    cache_files = []
    cache_folder = cache_dir(workspace)
    if cache_folder.exists():
        for path in cache_folder.glob("*"):
            if path.is_file() and not path.is_symlink():
                try:
                    cache_files.append((path, path.stat().st_mtime, path.stat().st_size))
                except OSError:
                    continue
    cache_files.sort(key=lambda item: item[1])
    total_cache = sum(item[2] for item in cache_files)
    for path, mtime, size in cache_files:
        if now - mtime > CACHE_TTL or total_cache > CACHE_MAX_BYTES:
            stats["cache"] += _safe_delete(path, roots, dry_run)
            total_cache -= size

    for kind in ("db", "config"):
        for path in list_snapshots(backups_dir(workspace), kind)[:-BACKUP_MAX]:
            stats["backups"] += _safe_delete(path, roots, dry_run)

    store = Store(workspace)
    if store.path.exists():
        if not dry_run:
            stats["items"] = store.prune_items(retention_days)
            stats["runs"] = store.prune_runs()
        else:
            stats["items"] = 0
            stats["runs"] = 0
    stats["disk"] = disk_usage(workspace)
    return stats
