import json
import sys

import limits

def _python_cmd() -> str:
    return "python" if sys.platform == "win32" else "python3"

def _fetch_text(result: dict) -> str:
    lines = []
    if result.get("dry_run"):
        lines.append("将要抓取 %d 个对象（dry-run，未发请求）：" % len(result.get("targets") or []))
        for row in result.get("targets") or []:
            lines.append("  - %s（%s）" % (row.get("name") or row.get("key"), row.get("source")))
        return "\n".join(lines)
    ok_rows = [row for row in result.get("subjects") or [] if not row.get("error") and row.get("items")]
    lines.append("抓取完成：%d 个对象写入快照（新写 %d、内容相同覆盖 %d）" % (
        len(ok_rows), result.get("written", 0) - result.get("overwritten", 0), result.get("overwritten", 0)))
    for row in result.get("subjects") or []:
        name = row.get("name") or row.get("key")
        if row.get("error"):
            lines.append("  - %s：失败 —— %s" % (name, row["error"]))
            continue
        detail = "%d 条" % row.get("items", 0)
        if row.get("path"):
            detail += "，%s" % row["path"]
        if row.get("overwritten"):
            detail += "（同内容覆盖）"
        if row.get("note"):
            detail += "（%s）" % row["note"]
        lines.append("  - %s：%s" % (name, detail))
    shown = {"%s：%s" % (row.get("name") or row.get("key"), row.get("error") or "") for row in result.get("subjects") or [] if row.get("error")}
    for message in result.get("errors") or []:
        if message not in shown:
            lines.append("  - 注意：%s" % message)
    avatars = result.get("avatars") or {}
    if avatars.get("requested"):
        lines.append("头像：下载 %d 张，失败 %d 张" % (avatars.get("loaded", 0), avatars.get("failed", 0)))
    covers = result.get("covers") or {}
    if covers:
        lines.append("封面：下载 %d 张，失败 %d 张" % (covers.get("loaded", 0), covers.get("failed", 0)))
    pruned = result.get("pruned") or {}
    if pruned:
        lines.append("清理：删除 %d 个超期日期目录、%d 张无引用封面（保留 %d 天）" % (
            len(pruned.get("removed") or []), len(pruned.get("covers") or []), result.get("retention_days", limits.RETENTION_DAYS)))
    if not result.get("written"):
        lines.append("没有写入任何快照；页面不会变化。")
    return "\n".join(lines)

def _build_text(payload: dict) -> str:
    page = payload.get("page") or {}
    lines = ["已生成单文件：result/%s（%d 条%s，%.0f KB）" % (
        page.get("name"), page.get("items", 0),
        "，封面 %d 张" % page.get("covers", 0) if page.get("covers") else "，无封面",
        float(page.get("bytes", 0)) / 1024.0)]
    if page.get("empty"):
        lines.append("提示：今天没有可用数据，已生成空态页；先运行 fetch。")
    return "\n".join(lines)

def _cleanup_text(payload: dict, dry_run: bool, result_days: object) -> str:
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

def _list_text(label: str, payload: dict) -> str:
    rows = payload["rows"]
    if not rows:
        return "%s：数据库里没有记录。\n先运行 fetch 抓取，或回 1 生成今日简报。" % label
    lines = ["%s 数据库：共 %d 天、%d 条" % (label, len(rows), payload["items"])]
    for row in rows:
        lines.append("  %s  %d 条 · %d 个对象 · %s" % (row["date"], row["items"], row["subjects"], " / ".join(row["sources"]) or "无"))
    lines.append("需要全库搜索页时：%s scripts/cli.py search --refresh" % _python_cmd())
    return "\n".join(lines)

def _search_text(result: dict) -> str:
    return "搜索页已重建：result/%s（近 %d 天 · %d 条%s）" % (
        result.get("name", "全库搜索.html"), limits.INDEX_MAX_DAYS, result.get("total", 0),
        "，超上限已截断" if result.get("truncated") else "")

def _edit_text(target: str, action: str, info: dict) -> str:
    if target == "person":
        person = info.get("person") or {}
        name = person.get("name") or info.get("identity")
        if action == "add":
            text = "%s关注：%s（%s）" % ("已更新" if info.get("action") == "updated" else "已添加", name, info.get("identity"))
        elif action == "rm":
            tail = "，并从 %d 个分区移除" % info["zones_updated"] if info.get("zones_updated") else ""
            text = "已删除关注：%s%s" % (info.get("identity"), tail)
        else:
            text = "已%s：%s" % ("启用" if info.get("action") == "enabled" else "停用", info.get("identity"))
        if info.get("notice"):
            text += "；提示：%s" % info["notice"]
        return text
    if target == "zone":
        if action == "add":
            return "已新建分区：%s%s" % (info.get("zone"), "，成员 %d 位" % len(info.get("members") or []) if info.get("members") else "")
        if action == "rm":
            return "已删除分区：%s" % info.get("zone")
        if action == "rename":
            return "已改名：%s → %s" % (info.get("from"), info.get("to"))
        if action == "assign":
            return "已分配 %d 位到分区 %s" % (len(info.get("added") or []), info.get("zone"))
        return "已从分区 %s 移除 %d 位" % (info.get("zone"), len(info.get("removed") or []))
    return "已设置 %s = %s" % (info.get("key"), info.get("value"))

def _show_config_text(config: dict) -> str:
    return json.dumps(config, ensure_ascii=False, indent=2)

def _show_people_text(rows: list) -> str:
    if not rows:
        return "关注名单为空。回 3 加人，例如「加 B 站 UP 123456」。"
    return "\n".join(["关注名单（%d 位）：" % len(rows)] + ["  - %s%s · %s" % (row["name"], "" if row["enabled"] else "（已停用）", row["identity"]) for row in rows])

def _show_zones_text(rows: list) -> str:
    if not rows:
        return "还没有自定义分区。回 4 新建，例如「新建分区 科技」。"
    return "\n".join(["自定义分区（%d 个）：" % len(rows)] + ["  - %s：%s" % (row["name"], "、".join(row["members"]) or "空") for row in rows])

def _show_schedule_text(payload: dict) -> str:
    lines = ["定时：每天 %s（只给示例命令，不会自动安装）" % payload["time"], "", "cron（Linux/macOS）：", "  " + payload["cron"], "", "Windows 计划任务：", "  " + payload["schtasks"]]
    lines.extend("注意：%s" % warning for warning in payload.get("warnings") or [])
    lines.extend(["", "说明：首次使用需要先在对话里回复 1–8 完成菜单选择，之后定时任务才能直接运行。"])
    return "\n".join(lines)

def _show_status_text(payload: dict) -> str:
    dates = payload["dates"]
    pages = payload["pages"]
    return "\n".join([
        "最后抓取：%s" % (payload.get("last_fetch_at") or "从未抓取"),
        "数据库：%d 份快照、%d 天（%s）" % (payload["snapshots"], len(dates), dates[-1] if dates else "空"),
        "生成过的期数：%d（最近：%s）" % (len(pages), pages[-1] if pages else "无"),
        "关注 %d 位 · 分区 %d 个" % (payload["people"], payload["zones"]),
    ])
