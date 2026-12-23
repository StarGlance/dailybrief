"""提交日志（commit journal）：update 的崩溃恢复协议。

阶段：prepared → applying → data_committed → committed。
- 每个文件写入后立即记录 applied（断电/崩溃后按“目标文件哈希 == 计划哈希”判断已完成）；
- 同一路径同哈希 → 幂等跳过；同一路径不同哈希 → 报 E_DB，绝不覆盖；
- 恢复入口仍是 `update --run <id>`，达到 committed 后不再修改任何文件。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from adapters import atomic_fs
from adapters import schema_jsonschema as schemas
from domain.errors import DatabaseError, IoError
from shared import constants as C


def new_journal(
    *,
    run_id: str,
    now: str,
    baselines: Dict[str, str],
    planned_snapshots: List[Dict[str, Any]],
    planned_media: List[Dict[str, Any]],
    state_after: Dict[str, Any],
    prune: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "schema_version": C.COMMIT_SCHEMA_VERSION,
        "run_id": run_id,
        "phase": "prepared",
        "created_at": now,
        "updated_at": now,
        "baselines": {"config_sha256": str(baselines.get("config_sha256") or ""), "store_baseline": str(baselines.get("store_baseline") or "")},
        "planned_snapshots": list(planned_snapshots),
        "planned_media": list(planned_media),
        "state_after": state_after,
        "prune": {"keep_from": str(prune.get("keep_from") or ""), "result_days": prune.get("result_days")},
        "applied": {"media": [], "snapshots": [], "state": False, "prune": None},
        "error": "",
    }


def save(staging: Any, run_id: str, journal: Dict[str, Any], now: str) -> None:
    journal["updated_at"] = now
    schemas.validate("commit-journal", journal, staging.base)
    staging.write_commit(run_id, journal)


def _target_hash_matches(target: Path, sha256: str) -> bool:
    if not target.is_file() or target.is_symlink():
        return False
    try:
        return atomic_fs.sha256_file(target) == sha256
    except OSError:
        return False


def _apply_media(staging: Any, repo: Any, run_id: str, journal: Dict[str, Any]) -> bool:
    applied: List[str] = journal["applied"]["media"]
    done = set(applied)
    changed = False
    for entry in journal["planned_media"]:
        rel = str(entry["rel"])
        sha = str(entry["sha256"])
        if rel in done:
            continue
        name = rel.split("/", 1)[1] if rel.startswith("covers/") else ""
        if not name:
            raise DatabaseError("媒体路径不合法：%s" % rel)
        target = repo.cover_abs(name)
        matches = _target_hash_matches(target, sha)
        if matches:
            applied.append(rel)
            done.add(rel)
            changed = True
            continue
        if target.exists():
            raise DatabaseError("媒体目标已存在不同内容：%s" % rel)
        source_name = str(entry.get("source") or "")
        if not source_name or not staging.has_media(run_id, source_name):
            raise IoError("staging 媒体缺失，无法提交：%s" % rel)
        data = staging.read_media(run_id, source_name)
        if atomic_fs.sha256_bytes(data) != sha:
            raise DatabaseError("staging 媒体哈希不一致：%s" % rel)
        repo.write_media(name, data)
        applied.append(rel)
        done.add(rel)
        changed = True
    return changed


def _apply_snapshots(staging: Any, repo: Any, run_id: str, journal: Dict[str, Any]) -> bool:
    applied: List[str] = journal["applied"]["snapshots"]
    done = set(applied)
    changed = False
    for entry in journal["planned_snapshots"]:
        rel = str(entry["rel"])
        sha = str(entry["sha256"])
        if rel in done:
            continue
        target = repo.snapshot_abs(rel)
        matches = _target_hash_matches(target, sha)
        if matches:
            applied.append(rel)
            done.add(rel)
            changed = True
            continue
        if target.exists() and not entry.get("overwrite"):
            raise DatabaseError("快照目标已存在不同内容：%s" % rel)
        if not staging.has_staged_snapshot(run_id, sha):
            raise IoError("staging 快照缺失，无法提交：%s" % rel)
        data = staging.read_staged_snapshot(run_id, sha)
        if atomic_fs.sha256_bytes(data) != sha:
            raise DatabaseError("staging 快照哈希不一致：%s" % rel)
        repo.write_snapshot_bytes(rel, data)
        applied.append(rel)
        done.add(rel)
        changed = True
    return changed


def apply_journal(staging: Any, repo: Any, run_id: str, journal: Dict[str, Any], clock: Any) -> Dict[str, Any]:
    """按阶段推进 journal；幂等、可重入。返回更新后的 journal。"""
    now = clock.now_iso()
    phase = journal.get("phase")
    if phase == "committed":
        return journal
    if phase not in C.JOURNAL_PHASES:
        raise DatabaseError("commit journal phase 不合法：%r" % phase)
    journal["error"] = ""
    if phase == "prepared":
        journal["phase"] = "applying"
        save(staging, run_id, journal, now)
    try:
        if journal["phase"] == "applying":
            if _apply_media(staging, repo, run_id, journal):
                save(staging, run_id, journal, now)
            if _apply_snapshots(staging, repo, run_id, journal):
                save(staging, run_id, journal, now)
            if not journal["applied"].get("state"):
                repo.save_state(journal["state_after"])
                journal["applied"]["state"] = True
                save(staging, run_id, journal, now)
            if journal["applied"].get("prune") is None:
                prune = journal.get("prune") or {}
                keep_from = str(prune.get("keep_from") or "")
                if keep_from:
                    pruned = repo.prune_date_dirs(keep_from, dry_run=False)
                    covers = repo.gc_covers(dry_run=False)
                    results = repo.prune_results(keep_from, dry_run=False) if prune.get("result_days") else {"removed": [], "failed": []}
                    journal["applied"]["prune"] = {
                        "keep_from": keep_from,
                        "removed": pruned.get("removed", []),
                        "failed": pruned.get("failed", []),
                        "covers": covers.get("removed", []),
                        "covers_failed": covers.get("failed", []),
                        "results": results.get("removed", []),
                    }
                else:
                    journal["applied"]["prune"] = {"keep_from": "", "removed": [], "failed": [], "covers": [], "covers_failed": [], "results": []}
                save(staging, run_id, journal, now)
            journal["phase"] = "data_committed"
            save(staging, run_id, journal, now)
        if journal["phase"] == "data_committed":
            journal["phase"] = "committed"
            save(staging, run_id, journal, now)
    except Exception as exc:
        journal["error"] = "%s：%s" % (type(exc).__name__, exc)
        try:
            save(staging, run_id, journal, now)
        except Exception:
            pass
        raise
    return journal


def commit_summary(journal: Dict[str, Any], resumed_from: Optional[str] = None) -> Dict[str, Any]:
    applied = journal.get("applied") or {}
    state_after = journal.get("state_after") or {}
    result = {
        "ok": True,
        "run": journal.get("run_id"),
        "phase": journal.get("phase"),
        "snapshots": list(applied.get("snapshots") or []),
        "media": list(applied.get("media") or []),
        "state": {
            "written": bool(applied.get("state")),
            "last_fetch_at": str(state_after.get("last_fetch_at") or ""),
            "people_cursor": int(state_after.get("people_cursor") or 0),
            "subjects": len(state_after.get("subjects") or []),
        },
        "prune": applied.get("prune"),
        "snapshots_written": len(applied.get("snapshots") or []),
        "media_written": len(applied.get("media") or []),
    }
    if resumed_from:
        result["resumed_from"] = resumed_from
    return result