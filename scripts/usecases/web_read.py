"""web-read 用例：按配置抓取热榜与关注列表，结果写入 staging（不写数据库）。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any, Dict, List, Optional

from domain import config_rules as config_mod
from domain import gate as gate_rules
from domain import rotation
from domain.errors import FetchAllError, UsageError
from domain.identity import config_sha256, person_identity
from shared import constants as limits


def _person_key(person: Dict[str, Any]) -> str:
    if person.get("platform") == "bilibili":
        return person_identity("bilibili", person.get("uid"))
    return person_identity("rss", url=person.get("url"))


def _target_row(person: Dict[str, Any]) -> Dict[str, str]:
    return {"source": str(person.get("platform") or ""), "key": _person_key(person), "name": str(person.get("name") or "")}


def plan_targets(config: Dict[str, Any], state: Dict[str, Any], subject_args: Optional[List[str]] = None) -> Dict[str, Any]:
    """计算本次要抓取的对象（不联网）。"""
    enabled = config_mod.enabled_people(config)
    settings = config.get("settings") or {}
    retention = int(settings.get(config_mod.SETTING_RETENTION, limits.RETENTION_DAYS))
    if subject_args:
        chosen: List[Dict[str, Any]] = []
        seen = set()
        enabled_index = {_person_key(person): person for person in enabled}
        for raw in subject_args:
            identity = config_mod.resolve_person_any(config, raw)
            if not identity:
                raise UsageError("找不到这个关注：%s" % str(raw)[:60])
            if identity not in enabled_index:
                raise UsageError("该关注已停用：%s" % str(raw)[:60])
            if identity in seen:
                continue
            seen.add(identity)
            chosen.append(enabled_index[identity])
        return {
            "mode": "subject",
            "people": chosen,
            "include_hot": False,
            "advance_people_cursor": False,
            "cursor_start": int(state.get("people_cursor") or 0),
            "cursor_next": int(state.get("people_cursor") or 0),
            "wrapped": False,
            "retention_days": retention,
            "targets": [_target_row(person) for person in chosen],
        }
    cursor = int(state.get("people_cursor") or 0)
    chosen, next_cursor = rotation.select_people(enabled, cursor)
    wrapped = len(enabled) > limits.MAX_SUBJECTS_PER_RUN
    start = cursor % len(enabled) if wrapped and enabled else 0
    return {
        "mode": "full",
        "people": chosen,
        "include_hot": True,
        "advance_people_cursor": True,
        "cursor_start": start,
        "cursor_next": int(next_cursor),
        "wrapped": wrapped,
        "retention_days": retention,
        "targets": [{"source": "douyin_hot", "key": "hot", "name": "抖音热榜"}] + [_target_row(person) for person in chosen],
    }


def plan_payload(plan: Dict[str, Any]) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "ok": True,
        "dry_run": True,
        "targets": plan["targets"],
        "people": len(plan["people"]),
        "hot": bool(plan["include_hot"]),
        "retention_days": plan["retention_days"],
        "mode": plan["mode"],
    }
    if plan["mode"] == "full":
        result["cursor"] = {"start": plan["cursor_start"], "next": plan["cursor_next"], "wrapped": plan["wrapped"]}
        if plan["wrapped"]:
            result["notice"] = "关注数超过单次上限 %d：本次抓取第 %d–%d 位（按名单轮转），下次从第 %d 位继续" % (
                limits.MAX_SUBJECTS_PER_RUN,
                plan["cursor_start"] + 1,
                plan["cursor_start"] + len(plan["people"]),
                plan["cursor_next"] + 1,
            )
    return result


def _run_task(task: Dict[str, Any], http: Any, deadline: float, sources: Any) -> Dict[str, Any]:
    kind = task["kind"]
    person = task.get("person") or {}
    try:
        if kind == "hot":
            row = sources.douyin.fetch_hot(http, deadline=deadline)
        elif kind == "bilibili":
            row = sources.bilibili.fetch_person(person, http, deadline=deadline)
        else:
            row = sources.rss.fetch_feed(person, http, deadline=deadline)
        row["error"] = ""
        return row
    except Exception as exc:  # 单个来源失败只影响自己
        return {
            "source": task["source"],
            "key": task["key"],
            "name": task["name"],
            "items": [],
            "avatar_url": "",
            "error": str(exc) or type(exc).__name__,
        }


def _finalize_row(row: Dict[str, Any]) -> Dict[str, Any]:
    items = [item for item in row.get("items") or [] if isinstance(item, dict)]
    error = str(row.get("error") or "")
    if error and not items:
        status = "error"
    elif not items:
        status = "empty"
    else:
        status = "ok"
    return {
        "source": str(row.get("source") or ""),
        "key": str(row.get("key") or ""),
        "name": str(row.get("name") or ""),
        "status": status,
        "error": error,
        "items": items,
        "avatar_url": str(row.get("avatar_url") or ""),
    }


def web_read(
    repo: Any,
    staging: Any,
    config: Dict[str, Any],
    state: Dict[str, Any],
    clock: Any,
    http: Any,
    *,
    subject_args: Optional[List[str]] = None,
    dry_run: bool = False,
    force: bool = False,
    sources: Any = None,
    persist: bool = True,
    store_baseline: Optional[str] = None,
) -> Dict[str, Any]:
    if sources is None:
        raise UsageError("web_read 需要来源适配器（由组合根注入）")
    gate_rules.require_pass(config, force=force, now_ts=gate_rules.now_ts_of(clock))
    plan = plan_targets(config, state, subject_args)
    if dry_run:
        return plan_payload(plan)
    fetched_at = clock.now_iso()
    date_str = clock.today()
    run_id = staging.new_run(clock, create=persist)
    onboarding = config.get("onboarding") or {}
    expires_at = (clock.now().replace(microsecond=0) + timedelta(seconds=limits.STAGING_TTL_SECONDS)).isoformat()
    baseline_value = (repo.store_baseline() if store_baseline is None else store_baseline) if persist else ""
    meta = {
        "schema_version": 1,
        "run_id": run_id,
        "created_at": fetched_at,
        "fetched_at": fetched_at,
        "date": date_str,
        "mode": plan["mode"],
        "selection_mode": plan["mode"],
        "gate_epoch": gate_rules.gate_epoch(config),
        "expires_at": expires_at,
        "subjects": [_person_key(person) for person in plan["people"]],
        "include_hot": bool(plan["include_hot"]),
        "retention_days": plan["retention_days"],
        "people_cursor": plan["cursor_start"],
        "next_cursor": plan["cursor_next"],
        "advance_people_cursor": bool(plan["advance_people_cursor"]),
        "config_sha256": config_sha256(config),
        "store_baseline": baseline_value,
        "tool_version": "",
    }
    from shared import paths

    meta["tool_version"] = paths.version(repo.base)
    if persist:
        staging.write_meta(run_id, meta)

    tasks: List[Dict[str, Any]] = []
    if plan["include_hot"]:
        tasks.append({"kind": "hot", "source": "douyin_hot", "key": "hot", "name": "抖音热榜"})
    for person in plan["people"]:
        platform = str(person.get("platform") or "")
        tasks.append({"kind": platform, "source": platform, "key": _person_key(person), "name": str(person.get("name") or ""), "person": person})

    deadline = clock.monotonic() + limits.FETCH_BUDGET_SECONDS
    results: List[Dict[str, Any]] = []
    if tasks:
        workers = max(1, min(limits.MAX_WORKERS, len(tasks)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="dailybrief-fetch") as pool:
            futures = [pool.submit(_run_task, task, http, deadline, sources) for task in tasks]
            for future in futures:
                try:
                    results.append(_finalize_row(future.result()))
                except Exception as exc:  # 理论上 _run_task 已兜底
                    results.append({"source": "", "key": "", "name": "", "status": "error", "error": str(exc), "items": [], "avatar_url": ""})

    hot_row: Optional[Dict[str, Any]] = None
    subject_rows: List[Dict[str, Any]] = []
    for task, row in zip(tasks, results):
        if task["kind"] == "hot":
            hot_row = row
        else:
            subject_rows.append(row)

    attempted = len(results)
    ok_count = sum(1 for row in results if row["status"] == "ok")
    failed_count = sum(1 for row in results if row["status"] == "error")
    total_items = sum(len(row["items"]) for row in results)
    all_failed = bool(attempted) and failed_count == attempted
    partial = failed_count > 0 and ok_count > 0
    empty = (total_items == 0) and failed_count == 0
    stats = {
        "subjects": len(subject_rows),
        "ok": ok_count,
        "failed": failed_count,
        "items": total_items,
        "partial": bool(partial),
        "all_failed": bool(all_failed),
        "empty": bool(empty),
    }
    web = {
        "schema_version": 1,
        "run_id": run_id,
        "fetched_at": fetched_at,
        "date": date_str,
        "hot": hot_row,
        "subjects": subject_rows,
        "stats": stats,
    }
    if persist:
        staging.write_web(run_id, web)
    if all_failed:
        errors_text = "；".join("%s：%s" % (row["name"] or row["key"], row["error"]) for row in results if row["error"])
        raise FetchAllError("全部来源抓取失败（%s）" % errors_text[:300], detail={"run": run_id, "stats": stats}, extra={"run": run_id}, )
    summary: Dict[str, Any] = {
        "ok": True,
        "dry_run": False,
        "run": run_id,
        "fetched_at": fetched_at,
        "date": date_str,
        "mode": plan["mode"],
        "include_hot": bool(plan["include_hot"]),
        "subjects": [
            {"source": row["source"], "key": row["key"], "name": row["name"], "status": row["status"], "items": len(row["items"]), "error": row["error"]}
            for row in subject_rows
        ],
        "hot": ({"status": hot_row["status"], "items": len(hot_row["items"]), "error": hot_row["error"]} if hot_row is not None else None),
        "stats": stats,
        "retention_days": plan["retention_days"],
        "people_cursor": {"start": plan["cursor_start"], "next": plan["cursor_next"]},
        "advance_people_cursor": bool(plan["advance_people_cursor"]),
        "empty": bool(empty),
    }
    if not persist:
        summary["web"] = web
    if plan["wrapped"]:
        summary["notice"] = "关注数超过单次上限 %d：本次抓取第 %d–%d 位（按名单轮转）" % (
            limits.MAX_SUBJECTS_PER_RUN,
            plan["cursor_start"] + 1,
            plan["cursor_start"] + len(plan["people"]),
        )
    return summary
