"""update 用例：校验基线后生成提交日志（commit journal），按阶段幂等提交数据库。"""
from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Tuple

from domain import diff_rules, gate as gate_rules, snapshot_rules, state as state_rules
from domain.errors import RunExpiredError, RunStaleError, UsageError
from domain.identity import config_sha256
from domain.models import item_from_wire
from shared import constants as limits
from shared.time import shift_date


def _check_gate_epoch(meta: Dict[str, Any], config: Dict[str, Any], run_id: str) -> None:
    if gate_rules.gate_epoch(config) != str(meta.get("gate_epoch") or ""):
        raise RunStaleError("菜单门禁在 run %s 之后重新武装：请重新执行 web-read" % run_id, extra={"run": run_id})


def _keep_from(today: str, days: int) -> str:
    return shift_date(today, -(max(1, int(days)) - 1))


def _cover_maps(batch: Dict[str, Any]) -> Tuple[Dict[Tuple[str, str], str], Dict[str, str]]:
    covers: Dict[Tuple[str, str], str] = {}
    for row in batch.get("items") or []:
        name = str(row.get("cover_file") or "")
        if name.startswith("covers/"):
            covers[(str(row.get("subject") or ""), str(row.get("id") or ""))] = name.split("/", 1)[1]
    avatars: Dict[str, str] = {}
    for row in batch.get("subjects") or []:
        name = str(row.get("avatar_file") or "")
        if name.startswith("covers/"):
            avatars[str(row.get("key") or "")] = name
    return covers, avatars


def _planned_media(repo: Any, staging: Any, run_id: str, batch: Dict[str, Any], atomic: Any) -> List[Dict[str, Any]]:
    planned: List[Dict[str, Any]] = []
    for name, info in sorted((batch.get("media") or {}).items()):
        rel = str(info.get("rel") or "")
        sha = str(info.get("sha256") or "")
        data = staging.read_media(run_id, name)
        if atomic.sha256_bytes(data) != sha:
            raise UsageError("staging 媒体与 batch 记录不一致：%s" % name)
        planned.append({"rel": rel, "sha256": sha, "bytes": len(data), "source": name, "role": str(info.get("kind") or "cover")})
    # URL→文件名缓存合并为 journal 管理的最后一个媒体文件
    existing_cache = repo.read_url_cache()
    merged = dict(existing_cache)
    for url, name in (batch.get("urls") or {}).items():
        if name and (repo.has_cover(str(name)) or staging.has_media(run_id, str(name))):
            merged[str(url)] = str(name)
    cache_payload = {"schema_version": 1, "urls": {k: merged[k] for k in sorted(merged)}}
    cache_bytes = atomic.dumps_json(cache_payload).encode("utf-8")
    staging.write_media(run_id, "_urls.json", cache_bytes)
    planned.append({"rel": "covers/_urls.json", "sha256": hashlib.sha256(cache_bytes).hexdigest(), "bytes": len(cache_bytes), "source": "_urls.json", "role": "cache"})
    return planned


def commit_update(repo: Any, staging: Any, config: Dict[str, Any], clock: Any, run_id: str, *, journal_mod: Any = None, atomic: Any = None) -> Dict[str, Any]:
    if journal_mod is None or atomic is None:
        raise UsageError("commit_update 需要 journal 与 atomic 适配器（由组合根注入）")
    meta = staging.read_meta(run_id)

    # 1) 已有 journal：已提交直接返回（幂等）；未完成则从断点恢复
    if staging.has_commit(run_id):
        journal = staging.read_commit(run_id)
        original_phase = journal.get("phase")
        if original_phase == "committed":
            summary = journal_mod.commit_summary(journal)
            summary["already_committed"] = True
            return summary
        now = clock.now_iso()
        if journal["phase"] == "prepared":
            # 恢复前再校验一次基线：prepared 阶段尚未写入任何数据
            if config_sha256(config) != (meta.get("config_sha256") or "") or repo.store_baseline() != (meta.get("store_baseline") or ""):
                raise RunStaleError("数据库在 run %s 之后发生了变化：无法继续提交，请重新 web-read" % run_id, extra={"run": run_id})
            _check_gate_epoch(meta, config, run_id)
        journal = journal_mod.apply_journal(staging, repo, run_id, journal, clock)
        return journal_mod.commit_summary(journal, resumed_from=original_phase)

    # 2) 全新提交：TTL + 基线
    age = staging.age_seconds(run_id, clock)
    if age > limits.STAGING_TTL_SECONDS:
        raise RunExpiredError("run %s 已过期（%.0f 秒），请重新执行 web-read" % (run_id, age), extra={"run": run_id})
    if not staging.has_stage(run_id, "diff"):
        raise UsageError("run %s 还没有 diff.json，请先执行 diff --run %s" % (run_id, run_id))
    if not staging.has_stage(run_id, "batch"):
        raise UsageError("run %s 还没有 batch.json，请先执行 grab --run %s" % (run_id, run_id))
    web = staging.read_web(run_id)
    diff = staging.read_diff(run_id)
    batch = staging.read_batch(run_id)
    if config_sha256(config) != (meta.get("config_sha256") or ""):
        raise RunStaleError("配置在 run %s 之后发生了变化：请重新执行 web-read" % run_id, extra={"run": run_id})
    _check_gate_epoch(meta, config, run_id)
    if repo.store_baseline() != (meta.get("store_baseline") or ""):
        raise RunStaleError("数据库在 run %s 之后发生了变化：请重新执行 web-read" % run_id, extra={"run": run_id})

    date_str = str(meta.get("date") or "")
    fetched_at = str(meta.get("fetched_at") or "")
    covers_map, avatars_map = _cover_maps(batch)
    web_rows: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for raw in ([web.get("hot")] if web.get("hot") else []) + list(web.get("subjects") or []):
        web_rows[(str(raw.get("source") or ""), str(raw.get("key") or ""))] = raw
    diff_rows: List[Dict[str, Any]] = ([diff.get("hot")] if diff.get("hot") else []) + list(diff.get("subjects") or [])

    index = repo.snapshot_index()
    planned_snapshots: List[Dict[str, Any]] = []
    for row in diff_rows:
        if row.get("status") != "ok" or not row.get("snapshot"):
            continue
        source = str(row["source"])
        key = str(row["key"])
        rel = str(row["snapshot"])
        web_row = web_rows.get((source, key)) or {}
        items = [item_from_wire(raw) for raw in web_row.get("items") or []]
        for item in items:
            name = covers_map.get((key, item.id), "")
            item.cover_file = snapshot_rules.normalize_cover_file(name) if name else ""
        avatar = snapshot_rules.normalize_avatar_file(avatars_map.get(key, ""))
        existing_names, previous = repo.last_snapshot_for_date(source, key, date_str)
        reference = previous
        if source == "douyin_hot":
            before = repo.latest_snapshot(source, key, shift_date(date_str, -1), index=index)
            reference = diff_rules.select_hot_reference(previous, before[1] if before is not None else None)
        diff_rules.preserve_hot_first_seen(source, items, reference)
        row_copy = dict(row)
        row_copy["avatar_file"] = avatar
        payload = diff_rules.build_snapshot_for_diff(row_copy, items, fetched_at, previous=previous)
        expected_name, overwritten = snapshot_rules.choose_target(existing_names, previous, payload["fingerprint"])
        expected_rel = diff_rules.snapshot_rel_path(source, key, date_str, expected_name)
        if expected_rel != rel or bool(row.get("overwrite")) != bool(overwritten):
            raise RunStaleError("快照规划与数据库现状不一致：%s（请重新执行 diff）" % rel, extra={"run": run_id})
        data = atomic.dumps_json(payload).encode("utf-8")
        sha = hashlib.sha256(data).hexdigest()
        staging.write_staged_snapshot(run_id, sha, data)
        planned_snapshots.append({"rel": rel, "sha256": sha, "overwrite": bool(row.get("overwrite"))})

    planned_media = _planned_media(repo, staging, run_id, batch, atomic)

    current_state = repo.load_state_checked()
    cursor_after = int(meta.get("next_cursor") or 0) if meta.get("advance_people_cursor") else int(current_state.get("people_cursor") or 0)
    state_rows: List[Dict[str, Any]] = []
    if web.get("hot") is not None:
        state_rows.append(web["hot"])
    state_rows.extend(web.get("subjects") or [])
    state_after = state_rules.build_state(
        fetched_at=fetched_at,
        retention_days=int(meta.get("retention_days") or limits.RETENTION_DAYS),
        people_cursor=cursor_after,
        subjects=state_rows,
    )
    prune = {"keep_from": _keep_from(clock.today(), int(meta.get("retention_days") or limits.RETENTION_DAYS)), "result_days": None}
    journal = journal_mod.new_journal(
        run_id=run_id,
        now=clock.now_iso(),
        baselines={"config_sha256": meta.get("config_sha256") or "", "store_baseline": meta.get("store_baseline") or ""},
        planned_snapshots=planned_snapshots,
        planned_media=planned_media,
        state_after=state_after,
        prune=prune,
    )
    staging.write_commit(run_id, journal)
    journal = journal_mod.apply_journal(staging, repo, run_id, journal, clock)
    result = journal_mod.commit_summary(journal)
    result["date"] = date_str
    return result
