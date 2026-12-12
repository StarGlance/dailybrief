#!/usr/bin/env python3
"""news-summary 6.3.0 command line entry.

Commands: entry / run / edit / show / doctor. No aliases, no second entry point.
The onboarding gate lives in cmd_run, not only in documentation.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from compose import compose_view_model
from config import (
    ConfigError,
    add_person,
    add_zone,
    default_to_user,
    find_people,
    import_v2,
    load_config,
    move_person,
    remove_person,
    remove_zone,
    rename_zone,
    save_config,
    set_setting,
    settings_version,
    unset_setting,
    validate_user,
)
from contracts import ContractError, validate_instance
from deliver import DeliveryError, deliver_html, list_reports
from doctor import backup as doctor_backup
from doctor import check as doctor_check
from doctor import cleanup as doctor_cleanup
from doctor import restore as doctor_restore
from entry import (
    MENU_VERSION,
    EntryError,
    choose as choose_entry,
    gate,
    is_onboarded,
    show as show_entry,
    skill_version,
)
from fetch import Fetcher
from images import enrich as enrich_images
from models import SOURCE_LABELS, ReportSpec, now_iso, person_identity
from paths import (
    PathError,
    ensure_dirs,
    entry_path,
    output_root,
    resolve_workspace,
    settings_path,
)
from render import render_html
from sources import SOURCES, enabled_sources
from store import MAX_QUERY_ITEMS, FileLock, Store, StoreError


def _add_workspace(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workspace", dest="workspace_sub", default=None, help="工作区；默认当前目录")
    parser.add_argument("--out", dest="out_sub", default=None, help="交付目录；默认 <skill>/result")
    parser.add_argument("--json", dest="json_sub", action="store_true", help="输出 JSON")


def _json_out(data: Dict[str, Any], as_json: bool, text: str = "") -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def summarize_freshness(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Live/cached sources, decided by mode_counts for mixed sources.

    A source that only served cache never counts as a live fetch, even when its
    aggregate mode is "mixed".
    """
    live_sources: List[str] = []
    cached_sources: List[str] = []
    checked_times: List[str] = []
    for result in results:
        source = str(result.get("source") or "")
        if not source:
            continue
        mode = str(result.get("mode") or "")
        counts = result.get("mode_counts") or {}
        online = 0
        cached = 0
        if mode == "mixed":
            online = int(counts.get("live", 0)) + int(counts.get("revalidated", 0))
            cached = (
                int(counts.get("cache", 0))
                + int(counts.get("stale-cache", 0))
                + int(counts.get("offline", 0))
            )
        elif mode in ("live", "revalidated"):
            online = 1
        elif mode in ("cache", "stale-cache", "offline"):
            cached = 1
        if online:
            live_sources.append(source)
            checked_times.append(str(result.get("checked_at") or ""))
        if cached:
            cached_sources.append(source)
    return {
        "live": live_sources,
        "cached": cached_sources,
        "last_live_at": max(checked_times) if checked_times else "",
    }


def _print_warning(warning: str, as_json: bool) -> None:
    if warning and not as_json:
        print("提示：%s" % warning, file=sys.stderr)


def _workspace_value(args: argparse.Namespace) -> Optional[str]:
    return getattr(args, "workspace_sub", None) or getattr(args, "workspace", None)


def _out_value(args: argparse.Namespace) -> Optional[str]:
    return getattr(args, "out_sub", None) or getattr(args, "out", None)


def cmd_entry(args: argparse.Namespace) -> int:
    choice = getattr(args, "choose", None)
    if choice is not None:
        workspace = resolve_workspace(_workspace_value(args), create=True)
        result = choose_entry(workspace, choice)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    workspace = resolve_workspace(_workspace_value(args), create=not args.dry_run)
    result = show_entry(
        workspace,
        as_json=args.json,
        mark=True,
        create=not args.dry_run,
        quiet=bool(getattr(args, "mark_only", False)),
        awaiting_choice=bool(getattr(args, "mark_only", False)),
        must_stop=bool(getattr(args, "mark_only", False)),
    )
    if getattr(args, "mark_only", False):
        if not result.get("marked"):
            raise OSError("无法写入 onboarding 状态：工作区不可写")
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    workspace = resolve_workspace(_workspace_value(args), create=not args.dry_run)
    out = _out_value(args)
    if not gate(workspace, force=bool(args.force), as_json=args.json, create=not args.dry_run):
        return 0

    config, source, warning = load_config(workspace)
    _print_warning(warning, args.json)
    days = args.days or int((config.get("content") or {}).get("entry_days", 7))
    days = max(1, min(30, int(days)))
    layout = args.layout or str((config.get("content") or {}).get("layout", "standard"))
    if layout not in ("standard", "magazine", "list"):
        layout = "standard"
    spec = ReportSpec(
        kind=args.kind,
        layout=layout,
        people=args.person or [],
        zones=args.zone or [],
        query=args.query or "",
        days=days,
        limit=min(100, max(0, int(args.limit or 0))),
        offline=bool(args.offline),
        fixtures=args.fixtures or "",
    )
    spec_errors = validate_instance(spec.to_dict(), "contracts.schema.json", "ReportSpec")
    if spec_errors:
        raise ContractError("；".join(spec_errors[:3]))
    names = enabled_sources(config)
    if args.dry_run:
        result = {
            "ok": True,
            "status": "planned",
            "generated": False,
            "dry_run": True,
            "workspace": str(workspace),
            "settings_source": source,
            "sources": names,
            "people": len(config.get("people") or []),
            "days": days,
            "layout": spec.layout,
            "output_root": str(output_root(workspace, out)),
        }
        _json_out(result, args.json)
        return 0

    ensure_dirs(workspace, out)
    started = now_iso()
    results: List[Dict[str, Any]] = []
    items = []
    errors: List[str] = []
    delivery = None
    store = Store(workspace)
    merged_duplicates = 0
    with FileLock(workspace):
        store.init()
        known_ids = store.known_ids()
        fetcher = Fetcher(workspace, spec, config, budget=90.0)
        for name in names:
            module = SOURCES.get(name)
            if module is None:
                errors.append("%s：未注册" % name)
                continue
            try:
                result = module.fetch(spec, config, fetcher)
            except Exception as exc:
                result = None
                errors.append("%s：%s" % (SOURCE_LABELS.get(name, name), str(exc)[:200]))
            if result is None:
                continue
            result_data = result.to_dict()
            result_errors = validate_instance(result_data, "contracts.schema.json", "SourceResult")
            if result_errors:
                errors.append("%s：返回结构不合法" % SOURCE_LABELS.get(name, name))
                continue
            results.append(result_data)
            if result.ok:
                try:
                    if len(result.items) > MAX_QUERY_ITEMS:
                        errors.append("%s：条目超过 %d，已截断" % (SOURCE_LABELS.get(name, name), MAX_QUERY_ITEMS))
                    store.upsert_items(result.items)
                    merged_duplicates += store.last_merged
                    items.extend(result.items)
                    if result.error:
                        errors.append("%s：%s" % (SOURCE_LABELS.get(name, name), result.error))
                except Exception as exc:
                    errors.append("%s：写入失败 %s" % (SOURCE_LABELS.get(name, name), str(exc)[:160]))
            else:
                errors.append("%s：%s" % (SOURCE_LABELS.get(name, name), result.error or "失败"))
        skipped_total = sum(int(result.get("skipped") or 0) for result in results)
        retention = int((config.get("content") or {}).get("retention_days", 180))
        store.prune_items(retention)
        stored_items = store.query_items(since_days=spec.days)
        if stored_items:
            enabled = set(names)
            items = [item for item in stored_items if item.source in enabled]
        new_id_set = {item.id for item in items if item.id not in known_ids}
        new_id_set |= store.unpushed_ids(spec.days)
        degraded = [
            SOURCE_LABELS.get(str(result.get("source")), str(result.get("source")))
            for result in results
            if result.get("degraded")
        ]
        source_modes = {
            str(result.get("source")): str(result.get("mode"))
            for result in results
            if result.get("source") and result.get("mode")
        }
        mode_counts_map = {
            str(result.get("source")): dict(result.get("mode_counts") or {})
            for result in results
            if result.get("source")
        }
        view_model = compose_view_model(
            items,
            config,
            spec,
            errors,
            degraded,
            source_modes,
            new_ids=new_id_set,
            skipped=skipped_total,
            mode_counts=mode_counts_map,
        )
        try:
            image_stats = enrich_images(view_model, fetcher, config)
        except Exception as exc:
            image_stats = {"enabled": True, "notice": "封面处理失败，已用文字卡：%s" % str(exc)[:120]}
        if image_stats.get("notice"):
            view_model.notice = (view_model.notice + " " + image_stats["notice"]).strip()
        view_errors = validate_instance(view_model.to_dict(), "contracts.schema.json", "ViewModel")
        if view_errors:
            raise ContractError("；".join(view_errors[:3]))
        page_count = int(view_model.meta.get("items", len(items)))
        new_count = int(view_model.meta.get("new", 0) or 0)
        html = render_html(view_model, config)
        degraded_for_size = False
        # Never hand back nothing: drop covers, then force list layout, then record failure.
        try:
            for step in range(3):
                try:
                    delivery = deliver_html(
                        html,
                        workspace,
                        config,
                        view_model.date,
                        out=out,
                        overwrite_archive=new_count > 0,
                        degraded_for_size=degraded_for_size,
                    )
                    break
                except DeliveryError:
                    if step == 0:
                        for section in view_model.sections:
                            for item in section.items:
                                item.cover_data = ""
                        degraded_for_size = True
                    elif step == 1:
                        view_model.meta["layout"] = "list"
                        degraded_for_size = True
                    else:
                        raise
                    html = render_html(view_model, config)
        except DeliveryError:
            store.record_run(started, spec.kind, False, {
                "items": 0,
                "sources": results,
                "errors": errors + ["交付失败：三步降级后仍超过体积上限"],
            })
            raise
        if degraded_for_size:
            view_model.meta["degraded_for_size"] = True
        rendered_ids = [item.id for section in view_model.sections for item in section.items]
        push_state = "ok"
        push_error = ""
        try:
            store.mark_pushed(rendered_ids, now_iso())
        except Exception as exc:
            push_state = "failed"
            push_error = str(exc)[:160]
        partial = push_state != "ok" or bool(errors)
        freshness = summarize_freshness(results)
        freshness["new_items"] = new_count
        freshness["skipped"] = skipped_total
        store.record_run(
            started,
            spec.kind,
            True,
            {
                "items": page_count,
                "sources": results,
                "errors": errors,
                "images": image_stats,
                "delivery": delivery.to_dict(),
                "freshness": freshness,
                "push_state": push_state,
                "partial": partial,
                "merged_duplicates": merged_duplicates,
            },
        )
    if args.json:
        _json_out(
            {
                "ok": True,
                "status": "ok",
                "generated": True,
                "delivery": delivery.to_dict() if delivery else None,
                "report": view_model.to_dict(),
                "sources": results,
                "errors": errors,
                "images": image_stats,
                "settings_source": source,
                "push_state": push_state,
                "partial": partial,
            },
            True,
        )
    else:
        print("已生成：%s" % (delivery.path if delivery else ""))
        if delivery:
            print("大小：%.2f MB · %d 条 · 归档：%s" % (delivery.size_bytes / 1024 / 1024, page_count, delivery.archive_path))
        if errors:
            print("部分来源失败：%s" % "；".join(errors[:3]))
        if push_state != "ok":
            print("提示：已推送标记失败（%s），下次运行可能重复显示 NEW。" % push_error)
        if partial:
            print("本次为部分成功：页面已生成，未完成的部分见上方提示。")
        print("下一步：可以说「加 示例UP主」或「换浅色」，也可以回 8 展开全部设置。")
    return 0


def _save_or_raise(workspace: Path, config: Dict[str, Any]) -> None:
    errors = validate_user(default_to_user(config), strict_identity=True)
    if errors:
        raise ConfigError("；".join(errors[:3]))
    save_config(workspace, config)


def _name_is_free(name: str, remaining: List[Dict[str, Any]], platform: str) -> bool:
    """True when no remaining follow of the same platform still uses the name."""
    for person in remaining:
        if str(person.get("平台") or "") != platform:
            continue
        if str(person.get("输入") or "").strip() == name:
            return False
    return True


def _sync_items_after_person_change(
    store: Store,
    person: Dict[str, Any],
    remaining: List[Dict[str, Any]],
    zone: str = "",
    delete: bool = False,
) -> List[str]:
    """Apply one follow's rm/mv to the DB without touching a namesake's rows."""
    warnings: List[str] = []
    if not store.path.exists():
        return warnings
    platform = str(person.get("平台") or "")
    name = str(person.get("输入") or "").strip()
    owner = person_identity(platform, str(person.get("id") or ""), str(person.get("url") or name))
    if owner:
        if delete:
            store.delete_owner(platform, owner)
        else:
            store.update_owner_zone(platform, owner, zone)
    if not name:
        return warnings
    if _name_is_free(name, remaining, platform):
        if delete:
            store.delete_author(name, source=platform)
        else:
            store.update_author_zone(name, zone, source=platform)
    else:
        # Never guess between the deleted follow and a namesake still followed:
        # owner-less rows stay until retention clears them.
        warnings.append("旧条目按名称无法安全清理（仍有同名关注「%s」）" % name)
    return warnings


def cmd_edit(args: argparse.Namespace) -> int:
    workspace = resolve_workspace(_workspace_value(args), create=True)
    ensure_dirs(workspace)
    config, source, warning = load_config(workspace)
    _print_warning(warning, args.json)
    command = args.edit_command
    changed = False
    message = ""
    store = Store(workspace)

    if command == "person":
        if args.person_command == "add":
            person = add_person(
                config,
                name=args.name or "",
                uid=args.uid or "",
                url=args.url or "",
                zone=args.zone or "关注",
                platform=args.platform,
            )
            message = "已保存：%s" % person.get("输入")
            changed = True
        elif args.person_command == "rm":
            matches = find_people(
                config, name=args.name or "", uid=args.uid or "", url=args.url or ""
            )
            remaining = [person for person in config.get("people") or [] if person not in matches]
            count = remove_person(
                config, name=args.name or "", uid=args.uid or "", url=args.url or ""
            )
            if not count:
                raise ConfigError("没有找到这个人")
            warnings: List[str] = []
            for person in matches:
                warnings += _sync_items_after_person_change(store, person, remaining, delete=True)
            message = "已删除 %d 个关注" % count
            if warnings:
                message += "；" + "；".join(warnings)
            changed = True
        elif args.person_command == "mv":
            matches = find_people(
                config, name=args.name or "", uid=args.uid or "", url=args.url or ""
            )
            remaining = [person for person in config.get("people") or [] if person not in matches]
            if not move_person(
                config, args.name or "", args.zone, uid=args.uid or "", url=args.url or ""
            ):
                raise ConfigError("没有找到这个人")
            warnings = []
            for person in matches:
                warnings += _sync_items_after_person_change(
                    store, person, remaining, zone=args.zone
                )
            message = "已移动到 %s" % args.zone
            if warnings:
                message += "；" + "；".join(warnings)
            changed = True
    elif command == "zone":
        if args.zone_command == "add":
            if not add_zone(config, args.name):
                raise ConfigError("分区已存在")
            message = "已新增分区：%s" % args.name
            changed = True
        elif args.zone_command == "rm":
            if not remove_zone(config, args.name):
                raise ConfigError("不能删除默认分区，或分区不存在")
            if store.path.exists():
                store.update_zone(args.name, "关注")
            message = "已删除分区：%s" % args.name
            changed = True
        elif args.zone_command == "rename":
            if not rename_zone(config, args.old, args.new):
                raise ConfigError("分区不存在或新名字为空")
            if store.path.exists():
                store.update_zone(args.old, args.new)
            message = "已重命名：%s -> %s" % (args.old, args.new)
            changed = True
    elif command == "setting":
        if args.setting_command == "set":
            set_setting(config, args.key, args.value)
            message = "已设置 %s = %s" % (args.key, args.value)
            changed = True
        else:
            unset_setting(config, args.key)
            message = "已恢复默认 %s" % args.key
            changed = True
    elif command == "source":
        name = args.name
        if name not in ("douyin_hot", "bilibili", "rss"):
            raise ConfigError("未知源：%s" % name)
        config.setdefault("sources", {})[name] = bool(args.enable)
        message = "已%s：%s" % ("启用" if args.enable else "关闭", name)
        changed = True
    elif command == "import":
        if not args.v2:
            raise ConfigError("请给 --v2 <v2 工作区>")
        count, skipped = import_v2(config, Path(args.v2).expanduser().resolve())
        message = "已导入 %d 个关注（跳过 %d 个缺 UID；不导入基线/历史）" % (count, skipped)
        changed = True

    if changed:
        _save_or_raise(workspace, config)
    result = {"ok": True, "changed": changed, "message": message, "settings": str(settings_path(workspace))}
    _json_out(result, args.json, message or "没有改动")
    return 0


def _show_status(
    workspace: Path,
    config: Dict[str, Any],
    source: str,
    out: Optional[str] = None,
) -> Dict[str, Any]:
    store = Store(workspace)
    root = output_root(workspace, out)
    writable = os.access(str(root if root.exists() else root.parent), os.W_OK)
    data: Dict[str, Any] = {
        "workspace": str(workspace),
        "version": skill_version(),
        "onboarded": is_onboarded(workspace),
        "settings_source": source,
        "settings_path": str(settings_path(workspace)),
        "db_schema": store.schema_version(),
        "settings_version": settings_version(workspace),
        "menu_version": MENU_VERSION,
        "people": len(config.get("people") or []),
        "zones": config.get("zones") or [],
        "sources": enabled_sources(config),
        "entry": str(entry_path(workspace, out)),
        "entry_exists": entry_path(workspace, out).exists(),
        "output_root": str(root),
        "output_writable": bool(writable),
    }
    if store.path.exists():
        data["db"] = str(store.path)
        data["items"] = store.count()
        data["last_run"] = store.last_run()
    else:
        data["db"] = str(store.path)
        data["items"] = 0
        data["last_run"] = None
    return data


def cmd_show(args: argparse.Namespace) -> int:
    workspace = resolve_workspace(_workspace_value(args), create=False)
    what = args.what_opt or args.what_pos or "status"
    out = _out_value(args)
    if what == "help":
        show_entry(workspace, as_json=args.json, mark=False, create=workspace.exists())
        return 0
    config, source, warning = load_config(workspace)
    _print_warning(warning, args.json)
    if what == "config":
        data = {"ok": True, "settings_source": source, "settings": default_to_user(config)}
    elif what == "people":
        data = {"ok": True, "people": config.get("people") or []}
    elif what == "sources":
        data = {"ok": True, "enabled": enabled_sources(config), "configured": config.get("sources") or {}}
    elif what == "schedule":
        time_value = str((config.get("schedule") or {}).get("time", "08:00"))
        target = str(workspace)
        hour, minute = time_value.split(":")
        cron = "%s %s * * * cd %s && %s %s --workspace %s run" % (
            minute,
            hour,
            shlex.quote(target),
            shlex.quote(sys.executable),
            shlex.quote(str(Path(__file__).resolve())),
            shlex.quote(target),
        )
        win = 'schtasks /Create /SC DAILY /TN "news-summary" /TR "\\"%s\\" \\"%s\\" --workspace \\"%s\\" run" /ST %s' % (
            sys.executable,
            Path(__file__).resolve(),
            target,
            time_value,
        )
        data = {
            "ok": True,
            "enabled": bool((config.get("schedule") or {}).get("enabled", True)),
            "time": time_value,
            "note": "只保存时间，不自动安装系统计划任务；下面是当前环境示例。",
            "commands": {"macOS/Linux (cron)": cron, "Windows (schtasks)": win},
        }
    elif what == "reports":
        data = {"ok": True, "reports": [str(path) for path in list_reports(workspace, out)]}
    elif what == "latest":
        data = {"ok": True, "entry": str(entry_path(workspace, out)), "exists": entry_path(workspace, out).exists()}
    else:
        data = _show_status(workspace, config, source, out)

    if what == "status":
        text = "\n".join(
            [
                "版本：%s" % data.get("version", ""),
                "工作区：%s" % data.get("workspace", ""),
                "菜单：%s" % ("已看过" if data.get("onboarded") else "未看过"),
                "设置来源：%s" % data.get("settings_source", ""),
                "结构：DB %s · 设置 %s · 菜单 %s"
                % (
                    "未初始化" if data.get("db_schema") is None else data.get("db_schema"),
                    "未初始化" if data.get("settings_version") is None else data.get("settings_version"),
                    "未初始化" if data.get("menu_version") is None else data.get("menu_version"),
                ),
                "关注：%d 人 · 分区：%s" % (data.get("people", 0), " / ".join(data.get("zones") or [])),
                "源：%s" % " / ".join(data.get("sources") or []),
                "条目：%s" % data.get("items", 0),
                "输出：%s%s" % (
                    data.get("output_root", ""),
                    "" if data.get("output_writable") else "（不可写，将回退工作区）",
                ),
                "入口：%s%s" % (data.get("entry", ""), "" if data.get("entry_exists") else "（还没生成）"),
                "提示：多个工作区共享同一输出根时，用 --out 隔离交付目录。",
            ]
        )
    elif what == "people":
        lines = ["关注名单："]
        for person in data.get("people") or []:
            lines.append("- %s · %s · %s" % (person.get("平台"), person.get("输入"), person.get("分区") or "关注"))
        text = "\n".join(lines) if len(lines) > 1 else "关注名单还是空的；可以说「加 示例UP主」。"
    elif what == "sources":
        text = "已启用：%s" % (" / ".join(data.get("enabled") or []) or "无")
    elif what == "schedule":
        commands = data.get("commands") or {}
        text = "定时：每天 %s（%s）\n%s\n%s" % (
            data.get("time"),
            "启用" if data.get("enabled") else "关闭",
            commands.get("macOS/Linux (cron)", ""),
            commands.get("Windows (schtasks)", ""),
        )
    elif what == "reports":
        text = "\n".join(data.get("reports") or []) or "还没有归档。"
    elif what == "latest":
        text = data.get("entry", "")
    elif what == "config":
        text = json.dumps(data.get("settings"), ensure_ascii=False, indent=2)
    else:
        text = json.dumps(data, ensure_ascii=False, indent=2)
    _json_out(data, args.json, text)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    workspace = resolve_workspace(_workspace_value(args), create=args.action in ("check", "backup", "restore", "cleanup"))
    if args.action == "backup":
        data = doctor_backup(workspace, args.what)
    elif args.action == "restore":
        data = doctor_restore(workspace, args.snapshot or "latest", args.what)
    elif args.action == "cleanup":
        config, _, _ = load_config(workspace)
        data = doctor_cleanup(workspace, config=config, dry_run=not args.apply, out=_out_value(args))
    else:
        data = doctor_check(
            workspace, fix=args.fix, deep=args.deep, release=bool(getattr(args, "release", False))
        )
    if args.action == "check":
        lines = ["自检：%s" % ("通过" if data.get("ok") else "有问题")]
        for item in data.get("checks") or []:
            lines.append("%s %s%s" % ("✓" if item.get("ok") else "✗", item.get("name"), ("：" + str(item.get("detail"))) if item.get("detail") else ""))
        text = "\n".join(lines)
    elif args.action == "cleanup":
        text = "清理%s：归档 %d · 封面 %d · 备份 %d · 条目 %d · 运行记录 %d" % (
            "预演（未删除）" if data.get("dry_run") else "完成",
            data.get("archives", 0),
            data.get("covers", 0),
            data.get("backups", 0),
            data.get("items", 0),
            data.get("runs", 0),
        )
    else:
        text = "\n".join(data.get("files") or []) or data.get("error", "完成")
    _json_out(data, args.json, text)
    return 0 if data.get("ok", False) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="news-summary", description="信息总结 6.3.0 · 日报 / 筛选 / 回看")
    parser.add_argument("--workspace", default=None, help="工作区；默认当前目录")
    parser.add_argument("--out", default=None, help="交付目录；默认 <skill>/result")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--debug", action="store_true", help="错误输出完整信息与堆栈")
    parser.add_argument("--version", action="version", version="%(prog)s " + skill_version())
    sub = parser.add_subparsers(dest="command", required=False)

    entry_parser = sub.add_parser("entry", help="打开 8 项菜单")
    _add_workspace(entry_parser)
    entry_parser.add_argument("--dry-run", action="store_true", help="只输出，不写状态")
    entry_action = entry_parser.add_mutually_exclusive_group()
    entry_action.add_argument(
        "--mark-only",
        action="store_true",
        help="只记录已看过菜单并等待选择，不打印；供 agent 复制 references/menu.md 后调用",
    )
    entry_action.add_argument(
        "--choose",
        type=int,
        choices=range(1, 9),
        default=None,
        help="记录用户的选择 1–8；不打印、不执行",
    )
    entry_parser.set_defaults(func=cmd_entry)

    run = sub.add_parser("run", help="生成页面")
    _add_workspace(run)
    run.add_argument("--kind", choices=["daily", "search", "archive"], default="daily")
    run.add_argument("--layout", choices=["standard", "magazine", "list"], default=None)
    run.add_argument("--person", action="append", default=[], help="只看向某人；可重复")
    run.add_argument("--zone", action="append", default=[], help="只看某分区；可重复")
    run.add_argument("--query", default="", help="关键词")
    run.add_argument("--days", type=int, default=0, help="回看天数；默认用设置")
    run.add_argument("--limit", type=int, default=0, help="每栏最多几条")
    run.add_argument("--offline", action="store_true", help="只用缓存，不联网")
    run.add_argument("--dry-run", action="store_true", help="只打印计划，不写文件")
    run.add_argument("--force", action="store_true", help="仅用户明确要求直接生成时使用")
    run.add_argument("--fixtures", default="", help=argparse.SUPPRESS)
    run.set_defaults(func=cmd_run)

    edit = sub.add_parser("edit", help="改设置")
    _add_workspace(edit)
    edit_sub = edit.add_subparsers(dest="edit_command", required=True)

    person = edit_sub.add_parser("person", help="关注名单")
    person_sub = person.add_subparsers(dest="person_command", required=True)
    person_add = person_sub.add_parser("add")
    person_add.add_argument("--name", default="")
    person_add.add_argument("--uid", default="")
    person_add.add_argument("--url", default="")
    person_add.add_argument("--zone", default="关注")
    person_add.add_argument("--platform", choices=["bilibili", "rss"], default="bilibili")
    person_rm = person_sub.add_parser("rm", help="按 UID/URL 删除；只给名称且同名多人时报错")
    person_rm.add_argument("--name", default="")
    person_rm.add_argument("--uid", default="")
    person_rm.add_argument("--url", default="")
    person_mv = person_sub.add_parser("mv", help="按 UID/URL 移动；只给名称且同名多人时报错")
    person_mv.add_argument("--name", default="")
    person_mv.add_argument("--uid", default="")
    person_mv.add_argument("--url", default="")
    person_mv.add_argument("--zone", required=True)

    zone = edit_sub.add_parser("zone")
    zone_sub = zone.add_subparsers(dest="zone_command", required=True)
    zone_add = zone_sub.add_parser("add")
    zone_add.add_argument("--name", required=True)
    zone_rm = zone_sub.add_parser("rm")
    zone_rm.add_argument("--name", required=True)
    zone_rename = zone_sub.add_parser("rename")
    zone_rename.add_argument("--old", required=True)
    zone_rename.add_argument("--new", required=True)

    setting = edit_sub.add_parser("setting")
    setting_sub = setting.add_subparsers(dest="setting_command", required=True)
    setting_set = setting_sub.add_parser("set")
    setting_set.add_argument("--key", required=True, help="如 外观.主色")
    setting_set.add_argument("--value", required=True)
    setting_unset = setting_sub.add_parser("unset")
    setting_unset.add_argument("--key", required=True)

    source = edit_sub.add_parser("source")
    source_sub = source.add_subparsers(dest="source_command", required=True)
    for name, enable in (("enable", True), ("disable", False)):
        node = source_sub.add_parser(name)
        node.add_argument("--name", required=True, choices=["douyin_hot", "bilibili", "rss"])
        node.set_defaults(enable=enable)

    imp = edit_sub.add_parser("import")
    imp.add_argument("--v2", required=True, help="v2 工作区（含 state.json）")
    edit.set_defaults(func=cmd_edit)

    show = sub.add_parser("show", help="查看状态/设置/帮助")
    _add_workspace(show)
    show.add_argument(
        "what_pos",
        nargs="?",
        choices=["status", "help", "config", "people", "sources", "schedule", "reports", "latest"],
        default=None,
    )
    show.add_argument(
        "--what",
        dest="what_opt",
        choices=["status", "help", "config", "people", "sources", "schedule", "reports", "latest"],
        default=None,
    )
    show.set_defaults(func=cmd_show)

    doctor = sub.add_parser("doctor", help="自检/备份/恢复/清理")
    _add_workspace(doctor)
    doctor.add_argument("action", nargs="?", choices=["check", "backup", "restore", "cleanup"], default="check")
    doctor.add_argument("--fix", action="store_true")
    doctor.add_argument("--deep", action="store_true")
    doctor.add_argument("--release", action="store_true", help="发布检查：要求 manifest.json 存在且校验通过")
    doctor.add_argument("--snapshot", default="latest")
    doctor.add_argument("--what", choices=["db", "config", "all"], default="db")
    doctor.add_argument("--apply", action="store_true", help="cleanup 真正删除；默认只预演")
    doctor.set_defaults(func=cmd_doctor)
    return parser


def _public_error(exc: Exception, debug: bool) -> str:
    text = str(exc)
    if debug:
        return text
    text = re.sub(r"[A-Za-z]:\\[^\s\"']+", "<path>", text)
    text = re.sub(r"/(?:home|Users|root|tmp|var|private)/[^\s\"']+", "<path>", text)
    return text[:300]


def main(argv: Optional[List[str]] = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    json_flag = "--json" in raw  # accept --json at any subcommand depth, as documented
    parser = build_parser()
    args = parser.parse_args([a for a in raw if a != "--json"])
    if json_flag or getattr(args, "json_sub", False):
        args.json = True
    if not getattr(args, "command", None):
        args.command = "entry"
        args.func = cmd_entry
        args.dry_run = False
        args.mark_only = False
        args.workspace_sub = None
    try:
        return int(args.func(args))
    except (ConfigError, ContractError, EntryError, StoreError, DeliveryError, PathError, OSError, ValueError) as exc:
        debug = bool(getattr(args, "debug", False))
        message = _public_error(exc, debug)
        if getattr(args, "json", False):
            payload: Dict[str, Any] = {"ok": False, "status": "error", "error": message}
            if debug:
                import traceback

                payload["traceback"] = traceback.format_exc()
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("错误：%s" % message, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
