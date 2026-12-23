"""render 用例：从数据库快照或已提交的 run 生成单文件日报页。"""
from __future__ import annotations

from contextlib import nullcontext
from typing import Any, Dict, Optional

from domain import config_rules as config_mod
from domain import errors, gate as gate_rules
from presentation import composer, inline_media, page_data, renderer
from shared import constants as limits
from shared import paths


def build_page(repo: Any, config: Dict[str, Any], page_date: str, version: Optional[str] = None, lock: Any = None) -> Dict[str, Any]:
    try:
        paths.validate_date_name(page_date)
    except paths.PathError as exc:
        raise errors.UsageError(str(exc)) from exc
    template_dir = paths.template_dir(repo.base)
    for name in renderer.TEMPLATE_FILES:
        renderer.read_template(template_dir, name)
    with (lock() if lock is not None else nullcontext()):
        view = composer.build_view(config, page_date, repo)
    enabled = bool((config.get("settings") or {}).get(config_mod.SETTING_COVERS, True))
    media_plan = inline_media.plan_media(view, repo, covers_enabled=enabled)
    covers, avatars, assets = media_plan["covers"], media_plan["avatars"], media_plan["assets"]
    stats = media_plan["stats"]
    if stats["covers"].get("skipped_page"):
        view["status"].append({"level": "warn", "text": "本期封面超过体积上限，%d 张改为文字卡" % stats["covers"]["skipped_page"]})
    detail_ids = page_data.detail_ids(view)
    tool_version = version or paths.version(repo.base)
    html_text = renderer.render_issue_html(view, page_date, covers, assets, avatars, detail_ids, template_dir, tool_version)
    payload = renderer.BOM + html_text.encode("utf-8")
    if len(payload) > limits.PAGE_HTML_MAX_BYTES:
        raise errors.RenderError("页面超过体积上限（%d 字节 > %d）" % (len(payload), limits.PAGE_HTML_MAX_BYTES))
    with (lock() if lock is not None else nullcontext()):
        seq = repo.next_sequence(page_date)
        name = paths.issue_file_name(page_date, seq)
        if repo.read_result(name) is not None:
            raise errors.RenderError("目标文件已存在：%s" % name)
        target = repo.publish_result(name, payload)
    return {
        "ok": True,
        "date": page_date,
        "sequence": seq,
        "name": name,
        "file": str(target),
        "bytes": len(payload),
        "items": view["totals"]["items"],
        "covers": stats["covers"]["used"],
        "cover_stats": stats["covers"],
        "avatars": stats["avatars"]["used"],
        "avatar_stats": stats["avatars"],
        "image_bytes": stats["bytes"],
        "detail_image_bytes": stats.get("detail_bytes", 0),
        "resized": stats["resized"],
        "empty": view["empty"],
        "data_date": view["data_date"],
    }


def render_page(repo: Any, clock: Any, config: Optional[Dict[str, Any]] = None, *, run_id: Optional[str] = None, page_date: Optional[str] = None, latest: bool = False, force: bool = False, load_commit: Any = None, load_meta: Any = None, lock: Any = None) -> Dict[str, Any]:
    """render 命令的用例入口：校验门禁后按 run/日期/最新一期生成页面。"""
    if config is None:
        config = repo.load()
    gate_rules.require_pass(config, force=force, now_ts=gate_rules.now_ts_of(clock))
    if run_id:
        if load_commit is None or load_meta is None:
            raise errors.UsageError("缺少 run 加载器")
        try:
            journal = load_commit(run_id)
        except errors.UsageError as exc:
            raise errors.UsageError("run %s 尚未提交完成：%s" % (run_id, exc), extra={"run": run_id})
        if journal.get("phase") != "committed":
            raise errors.UsageError("run %s 尚未提交完成（phase=%s），先执行 update --run %s" % (run_id, journal.get("phase"), run_id))
        meta = load_meta(run_id)
        page_date = page_date or str(meta.get("date") or clock.today())
    elif latest:
        found = repo.newest_issue()
        if found is None:
            raise errors.UsageError("还没有任何日报页，请先运行 run 或 render")
        page_date = found[0]
    elif not page_date:
        page_date = clock.today()
    result = build_page(repo, config, page_date, version=paths.version(repo.base), lock=lock)
    if run_id:
        result["run"] = run_id
    return result