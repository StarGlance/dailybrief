"""diff 用例：校验基线后，对 staging 的 web.json 计算 NEW、漂移与规划快照路径。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from domain import diff_rules, snapshot_rules
from domain.errors import RunExpiredError, RunStaleError
from domain.identity import config_sha256
from domain.models import item_from_wire
from shared import constants as limits
from shared.time import shift_date


def compute_diff(repo: Any, staging: Any, config: Dict[str, Any], clock: Any, run_id: str) -> Dict[str, Any]:
    meta = staging.read_meta(run_id)
    age = staging.age_seconds(run_id, clock)
    if age > limits.STAGING_TTL_SECONDS:
        raise RunExpiredError(
            "run %s 已过期（%.0f 秒前创建，超过 %d 秒上限）：请重新执行 web-read" % (run_id, age, limits.STAGING_TTL_SECONDS),
            extra={"run": run_id},
        )
    web = staging.read_web(run_id)
    current_config_sha = config_sha256(config)
    current_baseline = repo.store_baseline()
    baselines = {"config_sha256": meta.get("config_sha256") or "", "store_baseline": meta.get("store_baseline") or ""}
    if baselines["config_sha256"] != current_config_sha:
        raise RunStaleError("配置在 run %s 之后发生了变化：请重新执行 web-read" % run_id, extra={"run": run_id})
    if baselines["store_baseline"] != current_baseline:
        raise RunStaleError("数据库在 run %s 之后发生了变化：请重新执行 web-read" % run_id, extra={"run": run_id})

    date_str = str(meta.get("date") or web.get("date") or "")
    fetched_at = str(meta.get("fetched_at") or web.get("fetched_at") or "")
    cache: Dict[Any, Any] = {}
    index = repo.snapshot_index()

    def build_row(source_row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if source_row is None:
            return None
        source = str(source_row.get("source") or "")
        key = str(source_row.get("key") or "")
        name = str(source_row.get("name") or "")
        items = [item_from_wire(raw) for raw in source_row.get("items") or []]
        existing_names, last_payload = repo.last_snapshot_for_date(source, key, date_str)
        seen_ids, seen_urls = repo.history_keys(source, key, fetched_at, cache=cache, index=index)
        new_ids = diff_rules.new_flags(items, seen_ids, seen_urls)
        baseline = repo.latest_snapshot(source, key, shift_date(date_str, -1), cache=cache, index=index)
        reference = diff_rules.select_hot_reference(last_payload, baseline[1] if baseline is not None else None)
        diff_rules.preserve_hot_first_seen(source, items, reference)
        changed: List[Dict[str, Any]] = []
        if baseline is not None:
            try:
                changed = diff_rules.classify_changes(items, snapshot_rules.snapshot_items(baseline[1]))
            except Exception:
                changed = []
        row = diff_rules.plan_subject_diff(
            source=source,
            key=key,
            name=name,
            date_str=date_str,
            items=items,
            new_ids=new_ids,
            error=str(source_row.get("error") or ""),
            existing_names=existing_names,
            last_payload=last_payload,
            avatar_file="",
            changed=changed,
        )
        row["status"] = source_row.get("status") if source_row.get("status") in ("ok", "error", "empty") else row["status"]
        if row["status"] == "ok" and row.get("snapshot_name"):
            rel = diff_rules.snapshot_rel_path(source, key, date_str, row["snapshot_name"])
            row["snapshot"] = rel
        else:
            row["snapshot"] = None
            row["overwrite"] = False
        row.pop("snapshot_name", None)
        if source_row.get("avatar_url"):
            row["avatar_url"] = str(source_row.get("avatar_url") or "")
        return row

    hot_row = build_row(web.get("hot"))
    subject_rows: List[Dict[str, Any]] = []
    for raw in web.get("subjects") or []:
        built = build_row(raw)
        if built is not None:
            subject_rows.append(built)
    all_rows = ([hot_row] if hot_row else []) + subject_rows
    totals = diff_rules.diff_totals(all_rows)
    payload = {
        "schema_version": 1,
        "run_id": run_id,
        "fetched_at": fetched_at,
        "date": date_str,
        "baselines": baselines,
        "totals": totals,
        "hot": hot_row,
        "subjects": subject_rows,
    }
    staging.write_diff(run_id, payload)
    planned = [
        {
            "source": row["source"],
            "key": row["key"],
            "name": row["name"],
            "snapshot": row["snapshot"],
            "overwrite": row["overwrite"],
            "items": row["items"],
            "new_items": row["new_items"],
            "status": row["status"],
            "error": row["error"],
        }
        for row in all_rows
    ]
    return {
        "ok": True,
        "run": run_id,
        "date": date_str,
        "fetched_at": fetched_at,
        "totals": totals,
        "new_items": totals["new_items"],
        "planned": planned,
        "hot": planned[0] if hot_row else None,
        "subjects": planned[1:] if hot_row else planned,
    }
