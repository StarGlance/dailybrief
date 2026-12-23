"""run 用例：一条命令串联 web-read → diff → grab → update → render。"""
from __future__ import annotations

from contextlib import nullcontext
from typing import Any, Dict, List, Optional

from domain import errors, gate as gate_rules
from shared import paths
from usecases.commit_update import commit_update
from usecases.compute_diff import compute_diff
from usecases.grab_media import grab_media
from usecases.render_issue import build_page
from usecases.web_read import web_read


def run_all(
    repo: Any,
    staging: Any,
    config: Dict[str, Any],
    state: Dict[str, Any],
    clock: Any,
    http: Any,
    media: Any,
    sources: Any = None,
    journal: Any = None,
    atomic: Any = None,
    *,
    page_date: Optional[str] = None,
    subject_args: Optional[List[str]] = None,
    limit: Optional[int] = None,
    force: bool = False,
    lock: Any = None,
    store_baseline: Optional[str] = None,
) -> Dict[str, Any]:
    gate_rules.require_pass(config, force=force, now_ts=gate_rules.now_ts_of(clock))
    if page_date is not None:
        try:
            paths.validate_date_name(page_date)
        except paths.PathError as exc:
            raise errors.UsageError(str(exc)) from exc

    # 网络与 Pillow 解码均在全局 filelock 之外；锁只保护一致性检查和提交。
    summary = web_read(
        repo, staging, config, state, clock, http,
        subject_args=subject_args, dry_run=False, force=force, sources=sources,
        store_baseline=store_baseline,
    )
    run_id = summary["run"]
    with (lock() if lock is not None else nullcontext()):
        diff = compute_diff(repo, staging, config, clock, run_id)
    grab = grab_media(repo, staging, config, clock, http, media, run_id, limit=limit, force=force, sources=sources)
    with (lock() if lock is not None else nullcontext()):
        update = commit_update(repo, staging, config, clock, run_id, journal_mod=journal, atomic=atomic)
    date_for_page = page_date or summary["date"]
    page = build_page(repo, config, date_for_page, lock=lock)
    page["run"] = run_id
    return {
        "ok": True,
        "run": run_id,
        "date": date_for_page,
        "partial": bool((summary.get("stats") or {}).get("partial")),
        "web": {"run": run_id, "stats": summary["stats"], "subjects": summary["subjects"], "hot": summary.get("hot"), "notice": summary.get("notice")},
        "diff": {"totals": diff["totals"], "new_items": diff["new_items"]},
        "grab": {"stats": grab["stats"], "media": grab["media"]},
        "update": update,
        "render": page,
    }
