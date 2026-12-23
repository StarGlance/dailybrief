"""纯文本输出（只接数据/常量，不做 IO、不 import 业务模块）。"""
from __future__ import annotations

from typing import Any, Dict, List

from shared import constants as limits


def web_read_text(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    if result.get("dry_run"):
        lines.append("将要抓取 %d 个对象（dry-run，未发请求）：" % len(result.get("targets") or []))
        for row in result.get("targets") or []:
            lines.append("  - %s（%s）" % (row.get("name") or row.get("key"), row.get("source")))
        if result.get("notice"):
            lines.append("注意：%s" % result["notice"])
        return "\n".join(lines)
    stats = result.get("stats") or {}
    lines.append("web-read 完成：run %s（成功 %d / 失败 %d / 共 %d 条）" % (result.get("run"), stats.get("ok", 0), stats.get("failed", 0), stats.get("items", 0)))
    hot = result.get("hot")
    if hot:
        detail = "%d 条" % hot.get("items", 0) if hot.get("status") != "error" else "失败 —— %s" % hot.get("error")
        lines.append("  - 抖音热榜：%s" % detail)
    for row in result.get("subjects") or []:
        name = row.get("name") or row.get("key")
        if row.get("status") == "error":
            lines.append("  - %s：失败 —— %s" % (name, row.get("error")))
        elif row.get("status") == "empty":
            lines.append("  - %s：本次没有取到条目" % name)
        else:
            lines.append("  - %s：%d 条" % (name, row.get("items", 0)))
    if result.get("notice"):
        lines.append("注意：%s" % result["notice"])
    if result.get("empty"):
        lines.append("空结果：没有抓到任何条目（不是错误）。")
    elif stats.get("partial"):
        lines.append("部分来源失败：其余结果已写入 staging，可继续 diff。")
    lines.append("下一步：python3 scripts/cli.py diff --run %s" % result.get("run"))
    return "\n".join(lines)


def diff_text(result: Dict[str, Any]) -> str:
    totals = result.get("totals") or {}
    lines = ["diff 完成：run %s · 规划快照 %d 份（新写 %d、覆盖 %d）· 新增 %d 条" % (
        result.get("run"), totals.get("snapshots", 0), totals.get("new_snapshots", 0), totals.get("overwritten", 0), totals.get("new_items", 0))]
    for row in result.get("planned") or []:
        name = row.get("name") or row.get("key")
        if row.get("status") == "error":
            lines.append("  - %s：抓取失败，不写快照（%s）" % (name, row.get("error")))
        elif row.get("status") == "empty":
            lines.append("  - %s：空结果，不写快照" % name)
        else:
            lines.append("  - %s：%d 条，新增 %d → %s%s" % (name, row.get("items", 0), row.get("new_items", 0), row.get("snapshot"), "（同内容覆盖）" if row.get("overwrite") else ""))
    lines.append("下一步：python3 scripts/cli.py grab --run %s" % result.get("run"))
    return "\n".join(lines)


def grab_text(result: Dict[str, Any]) -> str:
    stats = result.get("stats") or {}
    lines = ["grab 完成：run %s · 下载 %d 张，失败 %d 张，跳过 %d 张，缓存命中 %d 次（媒体文件 %d 个）" % (
        result.get("run"), stats.get("downloaded", 0), stats.get("failed", 0), stats.get("skipped", 0), stats.get("cache_hits", 0), result.get("media", 0))]
    for row in result.get("subjects_detail") or []:
        if row.get("error"):
            lines.append("  - %s：头像失败 —— %s" % (row.get("key"), row.get("error")))
        elif row.get("avatar_file"):
            lines.append("  - %s：头像 %s" % (row.get("key"), row.get("avatar_file")))
    if stats.get("skipped"):
        lines.append("提示：受 --limit 限制，未下载的对象已跳过，可在 30 分钟内重新 grab。")
    lines.append("下一步：python3 scripts/cli.py update --run %s" % result.get("run"))
    return "\n".join(lines)


def update_text(result: Dict[str, Any]) -> str:
    lines = ["update 完成：run %s · phase=%s" % (result.get("run"), result.get("phase"))]
    if result.get("already_committed"):
        lines.append("该 run 已提交过，未做任何修改。")
    if result.get("resumed_from"):
        lines.append("从断点恢复：阶段 %s → %s" % (result.get("resumed_from"), result.get("phase")))
    state = result.get("state") or {}
    written = bool(state.get("written")) if isinstance(state, dict) else bool(state)
    lines.append("  写入快照 %d 份、媒体文件 %d 个、_state.json：%s" % (
        result.get("snapshots_written", 0), result.get("media_written", 0), "已更新" if written else "未变"))
    prune = result.get("prune") or {}
    if prune:
        lines.append("  清理：超期日期目录 %d 个、无引用封面 %d 张" % (len(prune.get("removed") or []), len(prune.get("covers") or [])))
    lines.append("下一步：python3 scripts/cli.py render --run %s" % result.get("run"))
    return "\n".join(lines)


def render_text(payload: Dict[str, Any]) -> str:
    page = payload.get("page") if isinstance(payload.get("page"), dict) else payload
    lines = ["已生成单文件：result/%s（%d 条%s，%.0f KB）" % (
        page.get("name"), page.get("items", 0),
        "，封面 %d 张" % page.get("covers", 0) if page.get("covers") else "，无封面",
        float(page.get("bytes", 0)) / 1024.0)]
    if page.get("empty"):
        lines.append("提示：今天没有可用数据，已生成空态页；先运行 web-read 或 run。")
    return "\n".join(lines)


def search_text(result: Dict[str, Any]) -> str:
    lines = ["搜索页：result/%s（近 %d 天 · %d 条，封面 %d 张，%.0f KB）%s" % (
        result.get("name", "全库搜索.html"), limits.INDEX_MAX_DAYS, result.get("total", 0), result.get("covers", 0),
        float(result.get("bytes", 0)) / 1024.0, "（已更新）" if result.get("changed") else "（无变化）")]
    if result.get("from") or result.get("to"):
        lines.append("覆盖日期：%s 至 %s" % (result.get("from") or "-", result.get("to") or "-"))
    return "\n".join(lines)


def cleanup_text(payload: Dict[str, Any], dry_run: bool, result_days: Any) -> str:
    prune = payload["prune"]
    lines = ["预演（未删除，加 --apply 才真删）：" if dry_run else "已清理："]
    lines.append("  超期日期目录 %d 个" % len(prune.get("removed") or []))
    lines.extend("    - %s" % name for name in (prune.get("removed") or [])[:20])
    if prune.get("failed"):
        lines.append("  删除失败 %d 项（保留未删）" % len(prune.get("failed") or []))
    lines.append("  无引用封面 %d 张" % len(prune.get("covers") or []))
    if prune.get("covers_failed"):
        lines.append("  封面删除失败 %d 张（保留未删）" % len(prune.get("covers_failed") or []))
    results = payload.get("results")
    if results:
        rows = results.get("removed") or []
        lines.append("  result/ 历史期 %d 个（保留 %s 天）" % (len(rows), result_days))
        lines.extend("    - %s" % name for name in rows[:20])
        if results.get("failed"):
            lines.append("  result/ 删除失败 %d 项（保留未删）" % len(results.get("failed") or []))
    search_info = payload.get("search")
    if search_info:
        if search_info.get("ok"):
            lines.append("  搜索页已刷新：result/%s（近 %d 天 · %d 条）" % (search_info.get("name", "全库搜索.html"), limits.INDEX_MAX_DAYS, search_info.get("total", 0)))
        else:
            lines.append("  搜索页刷新失败：%s" % search_info.get("error"))
    return "\n".join(lines)


def list_text(label: str, payload: Dict[str, Any]) -> str:
    lines = ["%s：%d 天有快照，共 %d 条（保留 %d 天）" % (label, payload.get("days", 0), payload.get("items", 0), payload.get("retention_days", limits.RETENTION_DAYS))]
    for row in payload.get("rows") or []:
        lines.append("  - %s：%d 条，%d 位关注（%s）%s" % (
            row["date"], row["items"], row["subjects"], "、".join(row["sources"]),
            "：" + "、".join(row["names"][:4]) if row.get("names") else ""))
    if not payload.get("rows"):
        lines.append("  （暂无数据）")
    return "\n".join(lines)


def show_config_text(config: Dict[str, Any]) -> str:
    settings = config.get("settings") or {}
    import json

    lines = ["config.json：", json.dumps(config, ensure_ascii=False, indent=2)]
    return "\n".join(lines)


def show_people_text(rows: List[Dict[str, Any]]) -> str:
    if not rows:
        return "还没有关注。用 people add 添加。"
    lines = ["关注名单（%d 位）：" % len(rows)]
    for index, row in enumerate(rows, 1):
        target = row.get("uid") or row.get("url") or ""
        state = "启用" if row.get("enabled") else "停用"
        lines.append("  %d. %s（%s · %s）%s" % (index, row.get("name"), row.get("identity"), state, " · %s" % target if target else ""))
    return "\n".join(lines)


def show_zones_text(rows: List[Dict[str, Any]]) -> str:
    if not rows:
        return "还没有分区。用 zones add 新建。"
    lines = ["分区（%d 个）：" % len(rows)]
    for index, row in enumerate(rows, 1):
        members = "、".join(row.get("members") or []) or "（空）"
        lines.append("  %d. %s：%s" % (index, row.get("name"), members))
    return "\n".join(lines)


def show_schedule_text(payload: Dict[str, Any]) -> str:
    lines = ["建议定时：每天 %s（本工具不自动安装定时任务）" % payload.get("time"), "  cron：%s" % payload.get("cron"), "  Windows：%s" % payload.get("schtasks")]
    for warning in payload.get("warnings") or []:
        lines.append("  注意：%s" % warning)
    return "\n".join(lines)


def show_status_text(payload: Dict[str, Any]) -> str:
    lines = ["上次抓取：%s" % (payload.get("last_fetch_at") or "从未"),
             "快照：%d 份，覆盖 %d 天（%s）" % (payload.get("snapshots", 0), len(payload.get("dates") or []), "至".join([payload["dates"][0], payload["dates"][-1]]) if payload.get("dates") else "空"),
             "关注：%d 位，分区：%d 个" % (payload.get("people", 0), payload.get("zones", 0)),
             "最近页面：%s" % ("、".join(payload.get("pages") or []) or "暂无")]
    return "\n".join(lines)


def run_text(result: Dict[str, Any]) -> str:
    web = result.get("web") or {}
    update = result.get("update") or {}
    page = result.get("render") or {}
    lines = ["一键 run 完成：run %s" % result.get("run")]
    lines.append("  抓取：成功 %d、失败 %d、共 %d 条；新增 %d 条" % (
        (web.get("stats") or {}).get("ok", 0), (web.get("stats") or {}).get("failed", 0), (web.get("stats") or {}).get("items", 0), (result.get("diff") or {}).get("new_items", 0)))
    lines.append("  提交：phase=%s，快照 %d 份，媒体 %d 个" % (update.get("phase"), update.get("snapshots_written", 0), update.get("media_written", 0)))
    lines.append("  页面：result/%s（%d 条%s，%.0f KB）" % (page.get("name"), page.get("items", 0), "，封面 %d 张" % page.get("covers", 0) if page.get("covers") else "，无封面", float(page.get("bytes", 0)) / 1024.0))
    if result.get("partial"):
        lines.append("  注意：部分来源失败，其余内容已正常提交。")
    return "\n".join(lines)


def check_text(result: Dict[str, Any]) -> str:
    lines = []
    for row in result.get("checks") or []:
        mark = "OK  " if row["ok"] else "FAIL"
        lines.append("[%s] %s — %s" % (mark, row["name"], row["detail"]))
        if row.get("fix"):
            lines.append("       修复：%s" % row["fix"])
    lines.append("")
    lines.append("结论：%s" % ("全部通过" if result.get("ok") else "存在问题，见上面 FAIL 项"))
    return "\n".join(lines)
