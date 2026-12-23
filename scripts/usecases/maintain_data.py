"""cleanup / check 用例：过期数据清理与环境自检（doctor）。"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from domain import config_rules as config_mod
from domain import errors, snapshot_rules
from presentation import renderer
from shared import constants as C
from shared import paths
from shared.time import shift_date
from usecases.refresh_search import refresh_search

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-.+]?[0-9A-Za-z.]+)?$")
SAMPLE_SEED = 0
SAMPLE_EXTRA = 5


def cleanup(repo: Any, staging: Any, config: Dict[str, Any], clock: Any, *, apply: bool = False, result_days: Optional[int] = None, refresh: bool = True) -> Dict[str, Any]:
    if result_days is not None and int(result_days) < 1:
        raise errors.UsageError("--result-days 必须是正整数")
    dry_run = not apply
    retention = int((config.get("settings") or {}).get(config_mod.SETTING_RETENTION, C.RETENTION_DAYS))
    keep_from = shift_date(clock.today(), -(max(0, retention - 1)))
    dirs = repo.prune_date_dirs(keep_from, dry_run=dry_run)
    covers = repo.gc_covers(dry_run=dry_run)
    prune = {
        "keep_from": keep_from,
        "removed": list(dirs.get("removed") or []),
        "failed": list(dirs.get("failed") or []),
        "covers": list(covers.get("removed") or []),
        "covers_failed": list(covers.get("failed") or []),
        "dry_run": dry_run,
    }
    payload: Dict[str, Any] = {"ok": True, "dry_run": dry_run, "keep_from": keep_from, "prune": prune}
    staging_result = staging.cleanup_expired_detailed(clock, dry_run=dry_run)
    payload["staging"] = {
        "removed": list(staging_result["removed"]),
        "protected": list(staging_result["protected"]),
        "failed": list(staging_result["failed"]),
        "dry_run": dry_run,
    }
    if result_days is not None:
        keep_results = shift_date(clock.today(), -(int(result_days) - 1))
        payload["results"] = repo.prune_results(keep_results, dry_run=dry_run)
    if not dry_run and refresh:
        try:
            info = refresh_search(repo, config, as_of=clock.today())
            payload["search"] = {"ok": True, "name": info.get("name"), "total": info.get("total"), "bytes": info.get("bytes"), "changed": info.get("changed")}
        except Exception as exc:  # 清理已成功，搜索页失败只降级提示
            payload["search"] = {"ok": False, "error": str(exc)}
    return payload


# ---------------- doctor / check ----------------

def _check(name: str, ok: bool, detail: str, fix: str = "") -> Dict[str, Any]:
    row: Dict[str, Any] = {"name": name, "ok": bool(ok), "detail": detail}
    if fix and not ok:
        row["fix"] = fix
    return row


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _check_python() -> Dict[str, Any]:
    ok = sys.version_info >= C.MIN_PYTHON
    return _check("python", ok, "Python %d.%d.%d" % sys.version_info[:3], "需要 Python %d.%d 或更高版本" % C.MIN_PYTHON)


def _check_version(version: str) -> Dict[str, Any]:
    return _check("version", bool(VERSION_RE.match(version)), "VERSION = %s" % (version or "缺失"), "VERSION 文件缺失或格式不对（例如 8.0.0）")


def _check_version_strings(version: str, root: Path) -> Dict[str, Any]:
    markers: Tuple[Tuple[str, Path, str], ...] = (
        ("SKILL.md", Path("SKILL.md"), 'version: "%s"' % version),
        ("pyproject.toml", Path("pyproject.toml"), 'version = "%s"' % version),
        ("constants.py", Path("scripts") / "shared" / "constants.py", "dailybrief/%s" % version),
        ("cli.py", Path("scripts") / "cli.py", "DailyBrief %s" % version),
    )
    mismatched: List[str] = []
    for label, relative, marker in markers:
        content = _read_text(root / relative)
        if content is None:
            mismatched.append("%s（缺失）" % label)
        elif marker not in content:
            mismatched.append(label)
    detail = "版本串一致：VERSION / SKILL.md / pyproject.toml / constants.py / cli.py 均为 %s" % version if not mismatched else "版本串不一致：%s" % "、".join(mismatched)
    return _check("versions", not mismatched, detail, "把各处 version 同步为 VERSION 里的值，再重建 manifest")


def _check_config(repo: Any) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    try:
        config = repo.load()
    except Exception as exc:
        return _check("config", False, str(exc), "按提示修正 config.json；或在对话里重新设置该字段"), None
    people = len(config.get("people") or [])
    zones = len(config.get("zones") or [])
    return _check("config", True, "config.json 可解析：%d 位关注、%d 个分区" % (people, zones)), config


def _check_write(root: Path, probe_write: bool) -> Dict[str, Any]:
    if not probe_write:
        # 默认只读：不创建任何目录或文件
        writable = os.access(str(root), os.W_OK)
        detail = "项目目录可写（只读检查，未试写）" if writable else "项目目录不可写"
        for folder in (paths.database_dir(root), paths.result_dir(root)):
            if folder.exists() and (not folder.is_dir() or not os.access(str(folder), os.W_OK)):
                writable = False
                detail = "%s 不可写" % folder.name
        return _check("write", writable, detail, "检查目录权限或磁盘空间；需要实测可加 --probe-write")
    try:
        paths.ensure_dirs(root)
    except OSError as exc:
        return _check("write", False, "无法创建 database/ 或 result/：%s" % exc, "检查目录权限或磁盘空间")
    try:
        database = paths.database_dir(root)
        result = paths.result_dir(root)
        for folder in (database, result):
            probe = folder / ".write-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
    except OSError as exc:
        return _check("write", False, "database/ 或 result/ 不可写：%s" % exc, "检查目录权限或磁盘空间")
    return _check("write", True, "database/ 与 result/ 可写（已实际试写）")


def _check_database(repo: Any) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    try:
        snapshots = repo.scan_snapshots()
    except Exception as exc:
        return _check("database", False, "database/ 无法读取：%s" % exc, "检查 database/ 是否被破坏"), []
    dates = sorted({row["date"] for row in snapshots})
    detail = "%d 份快照、%d 天（%s）" % (len(snapshots), len(dates), dates[-1] if dates else "空")
    return _check("database", True, detail), snapshots


def _sample_snapshots(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    latest: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in rows:
        latest[(row["source"], row["key"])] = row
    newest = list(latest.values())
    newest_paths = {row["path"] for row in newest}
    rest = sorted((row for row in rows if row["path"] not in newest_paths), key=lambda row: str(row["path"]))
    extra = random.Random(SAMPLE_SEED).sample(rest, min(SAMPLE_EXTRA, len(rest))) if rest else []
    return newest + extra


def _snapshot_problems(repo: Any, row: Dict[str, Any]) -> List[str]:
    problems: List[str] = []
    try:
        data = repo.load_snapshot(row["path"])
    except Exception as exc:
        return [str(exc)]
    items = data.get("items")
    if not isinstance(items, list):
        return ["items 不是数组"]
    avatar = data.get("avatar_file")
    if avatar not in (None, "") and snapshot_rules.normalize_avatar_file(avatar) != avatar:
        problems.append("avatar_file 路径形状应为 covers/<文件名>")
    for index, entry in enumerate(items):
        if not isinstance(entry, dict):
            problems.append("第 %d 条不是对象" % (index + 1))
            continue
        if not str(entry.get("id") or "").strip() or not str(entry.get("title") or "").strip():
            problems.append("第 %d 条缺少 id 或 title" % (index + 1))
        cover = str(entry.get("cover_file") or "")
        if cover and snapshot_rules.normalize_cover_file(cover) != cover:
            problems.append("第 %d 条 cover_file 路径形状应为 covers/<文件名>" % (index + 1))
    return problems


def _check_snapshots(repo: Any, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return _check("snapshots", True, "暂无快照，跳过抽样")
    sample = _sample_snapshots(rows)
    problems: List[str] = []
    first_bad = ""
    for row in sample:
        for problem in _snapshot_problems(repo, row):
            problems.append("%s: %s" % (row["path"], problem))
            first_bad = first_bad or row["path"]
    if not problems:
        return _check("snapshots", True, "抽查 %d 份快照，全部通过" % len(sample))
    detail = "抽查 %d 份快照发现 %d 处问题：%s（首个：%s）" % (len(sample), len(problems), "；".join(problems[:3]), first_bad)
    return _check("snapshots", False, detail, "删除 database/ 下对应损坏快照（或等保留期过期）后重新 run")


def _check_state(repo: Any) -> Dict[str, Any]:
    try:
        state = repo.load_state_checked()
    except Exception as exc:
        return _check("state", False, "_state.json 无法读取：%s" % exc, "删除 _state.json 后重新 run（会按空状态重建）")
    return _check("state", True, "_state.json 可解析：%d 个对象的最近状态" % len(state.get("subjects") or []))


def _check_schemas(root: Path) -> Dict[str, Any]:
    folder = paths.schemas_dir(root)
    expected = ("config", "snapshot", "state", "staging-run", "web-read", "diff", "media-batch", "commit-journal", "cache")
    missing = [name for name in expected if not (folder / (name + ".schema.json")).is_file()]
    if missing:
        return _check("schemas", False, "缺少 schema：%s" % "、".join(missing), "从发布包恢复 schemas/ 目录")
    return _check("schemas", True, "schemas/ 齐全（9 个）")


def _check_templates(root: Path) -> Dict[str, Any]:
    template_dir = paths.template_dir(root)
    missing = [name for name in renderer.TEMPLATE_FILES if not (template_dir / name).is_file()]
    return _check("templates", not missing, "模板齐全" if not missing else "缺少：%s" % "、".join(missing), "从发布包里恢复 assets/template/ 下的文件")


def _check_menu(root: Path) -> Dict[str, Any]:
    menu = paths.references_dir(root) / "menu.md"
    if not menu.is_file():
        return _check("menu", False, "references/menu.md 缺失", "恢复 references/menu.md 的原文菜单（8 项 + 回数字说明）")
    text = _read_text(menu) or ""
    numbers = re.findall(r"^([1-8])｜", text, flags=re.MULTILINE)
    problems: List[str] = []
    missing = [str(index) for index in range(1, 9) if numbers.count(str(index)) != 1]
    if missing:
        problems.append("编号项缺失或重复：%s" % "、".join(missing))
    if "回数字继续" not in text:
        problems.append("缺少「回数字继续」说明")
    if problems:
        return _check("menu", False, "references/menu.md 结构异常：%s" % "；".join(problems), "恢复 references/menu.md 的原文菜单（8 项 + 回数字说明）")
    return _check("menu", True, "references/menu.md 存在（8 项编号 + 回数字说明）")


def _check_manifest(root: Path, version: str) -> Dict[str, Any]:
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return _check("manifest", False, "manifest.json 缺失", "运行 python3 tools/build_manifest.py 生成")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _check("manifest", False, "manifest.json 无法读取：%s" % exc, "重新运行 python3 tools/build_manifest.py")
    rows = manifest.get("files") or []
    bad: List[str] = []
    for row in rows:
        path = root / str(row.get("path") or "")
        if not path.is_file():
            bad.append("%s（缺失）" % row.get("path"))
            continue
        if _hash_file(path) != row.get("sha256"):
            bad.append("%s（哈希不符）" % row.get("path"))
    manifest_version = str(manifest.get("version") or "")
    version_ok = manifest_version == version
    detail = "manifest 校验通过（%d 个文件）" % len(rows) if not bad and version_ok else "manifest 异常：版本 %s，问题 %d 处%s" % (manifest_version or "未知", len(bad), "：" + "、".join(bad[:3]) if bad else "")
    return _check("manifest", not bad and version_ok, detail, "重新运行 python3 tools/build_manifest.py；改过任何文件后必须重建 manifest")


def _check_dependencies() -> Dict[str, Any]:
    required = [("click", "click"), ("urllib3", "urllib3"), ("tenacity", "tenacity"), ("feedparser", "feedparser"), ("defusedxml", "defusedxml"), ("filelock", "filelock"), ("jsonschema", "jsonschema"), ("rfc3339-validator", "rfc3339_validator")]
    missing: List[str] = []
    for label, module in required:
        try:
            __import__(module)
        except Exception:
            missing.append(label)
    pillow = ""
    try:
        import PIL  # noqa: F401

        pillow = "；Pillow 可用（图片会按规格重新编码）"
    except Exception:
        pillow = "；Pillow 未安装（图片原样内联，不重编码）"
    if missing:
        return _check("dependencies", False, "缺少依赖：%s" % "、".join(missing), "运行 pip install -r requirements.lock")
    try:
        from jsonschema import FormatChecker
        if "date-time" not in FormatChecker().checkers:
            return _check("dependencies", False, "date-time 格式校验未注册", "重新按 requirements.lock 安装 rfc3339-validator 后重启进程")
    except Exception as exc:
        return _check("dependencies", False, "时间格式校验不可用：%s" % exc, "重新安装 requirements.lock")
    return _check("dependencies", True, "核心依赖齐全（click/urllib3/tenacity/feedparser/defusedxml/filelock/jsonschema/rfc3339-validator）" + pillow)


def _check_settings(config: Dict[str, Any]) -> Dict[str, Any]:
    settings = config.get("settings") or {}
    return _check(
        "settings",
        True,
        "每人 %s 条 · 热榜 %s 条 · 保留 %s 天 · 定时 %s · 封面 %s"
        % (settings.get(config_mod.SETTING_PER_PERSON), settings.get(config_mod.SETTING_HOT), settings.get(config_mod.SETTING_RETENTION), settings.get(config_mod.SETTING_TIME), "开" if settings.get(config_mod.SETTING_COVERS) else "关"),
    )


def check(repo: Any, staging: Any, clock: Any, *, probe_write: bool = False) -> Dict[str, Any]:
    root = repo.base
    version = paths.version(root)
    checks: List[Dict[str, Any]] = [_check_python(), _check_version(version), _check_version_strings(version, root)]
    config_row, config = _check_config(repo)
    checks.append(config_row)
    checks.append(_check_write(root, probe_write))
    db_row, snapshots = _check_database(repo)
    checks.append(db_row)
    try:
        checks.append(_check_snapshots(repo, snapshots))
    except Exception as exc:
        checks.append(_check("snapshots", False, "快照抽样失败：%s" % exc, "检查 database/ 是否被破坏"))
    checks.append(_check_state(repo))
    checks.append(_check_schemas(root))
    checks.append(_check_templates(root))
    checks.append(_check_menu(root))
    checks.append(_check_dependencies())
    checks.append(_check_manifest(root, version))
    if config is not None:
        checks.append(_check_settings(config))
    return {"ok": all(bool(row["ok"]) for row in checks), "version": version, "checks": checks}