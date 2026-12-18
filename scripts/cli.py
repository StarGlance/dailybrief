#!/usr/bin/env python3

import argparse
import os
import sys
import traceback
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import commands
import config as config_mod
import database
import doctor
import entry
import fetch as fetch_mod
import paths
import render
import search as search_mod
from commands import CliError, EXIT_ERROR, EXIT_OK, emit_json
from models import TimeError

DESCRIPTION = "dailybrief 7.0.1 · 每日社媒简报"

_ERROR_CODE_MAP = (
    (CliError, "E_GATE"),
    (config_mod.ConfigError, "E_CONFIG"),
    (entry.EntryError, "E_ENTRY"),
    (render.RenderError, "E_RENDER"),
    (search_mod.SearchError, "E_SEARCH"),
    (database.DatabaseError, "E_DB"),
    (paths.PathError, "E_PATH"),
    (fetch_mod.FetchError, "E_FETCH"),
    (TimeError, "E_DB"),
    (OSError, "E_PATH"),
)
_CLI_ERRORS = tuple(error_type for error_type, _ in _ERROR_CODE_MAP)

def _error_code(exc: BaseException) -> str:
    for error_type, code in _ERROR_CODE_MAP:
        if isinstance(exc, error_type):
            return code
    return "E_INTERNAL"

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dailybrief", description=DESCRIPTION)
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON")
    parser.add_argument("--version", action="store_true", help="显示版本")
    sub = parser.add_subparsers(dest="command")

    p_entry = sub.add_parser("entry", help="门禁与菜单")
    p_entry.add_argument("--mark-only", action="store_true", help="只记录已展示菜单")
    p_entry.add_argument("--choose", type=int, default=None, help="记录菜单选择 1–8")
    p_entry.add_argument("--force", action="store_true", help="跳过门禁（需用户明确要求）")

    p_fetch = sub.add_parser("fetch", help="只抓取并写入 database/")
    p_fetch.add_argument("--dry-run", action="store_true", help="只列出将要抓取的对象")
    p_fetch.add_argument("--subject", action="append", default=None, help="只抓指定关注（身份键 / UID / 链接 / 显示名，可重复）")
    p_fetch.add_argument("--force", action="store_true", help="跳过门禁")

    p_build = sub.add_parser("build", help="只读 database/ 生成单文件网页")
    p_build.add_argument("--date", default=None, help="页面日期 YYYY-MM-DD（默认今天）")
    p_build.add_argument("--force", action="store_true", help="跳过门禁")

    p_run = sub.add_parser("run", help="先抓取再生成（今日简报）")
    p_run.add_argument("--date", default=None, help="页面日期 YYYY-MM-DD（默认今天）")
    p_run.add_argument("--force", action="store_true", help="跳过门禁")

    p_cleanup = sub.add_parser("cleanup", help="清理超期数据（默认只预演）")
    p_cleanup.add_argument("--apply", action="store_true", help="真的删除")
    p_cleanup.add_argument("--result-days", type=int, default=None, help="同时清理 result/ 里早于 N 天的期")

    p_list = sub.add_parser("list", help="调取数据库清单")
    p_list.add_argument("--days", type=int, default=None, help="最近 N 天")
    p_list.add_argument("--month", default=None, help="指定月份 YYYY-MM")

    p_search = sub.add_parser("search", help="重建全库搜索页")
    p_search.add_argument("--refresh", action="store_true", help="重建 result/全库搜索.html")
    p_search.add_argument("--force", action="store_true", help="跳过门禁")

    p_doctor = sub.add_parser("doctor", help="自检")
    p_doctor.add_argument("action", nargs="?", default="check", choices=["check"])

    p_show = sub.add_parser("show", help="查看当前配置与状态")
    p_show.add_argument("show_target", choices=["config", "people", "zones", "schedule", "status"])

    p_edit = sub.add_parser("edit", help="修改关注 / 分区 / 设置")
    p_edit.add_argument("edit_target", choices=["person", "zone", "setting"])
    p_edit.add_argument("action", choices=["add", "rm", "rename", "assign", "unassign", "set", "enable", "disable"])
    p_edit.add_argument("--platform", default="", choices=["", "bilibili", "rss"])
    p_edit.add_argument("--name", default="")
    p_edit.add_argument("--uid", default="")
    p_edit.add_argument("--url", default="")
    p_edit.add_argument("--to", default="")
    p_edit.add_argument("--member", action="append", default=None)
    p_edit.add_argument("--key", default="")
    p_edit.add_argument("--value", default="")
    return parser

_COMMANDS = {
    "entry": commands.cmd_entry,
    "fetch": commands.cmd_fetch,
    "build": commands.cmd_build,
    "run": commands.cmd_run,
    "cleanup": commands.cmd_cleanup,
    "list": commands.cmd_list,
    "search": commands.cmd_search,
    "edit": commands.cmd_edit,
    "show": commands.cmd_show,
    "doctor": commands.cmd_doctor,
}

def main(argv: Optional[List[str]] = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in args_list
    if as_json:
        args_list = [item for item in args_list if item != "--json"]
    parser = build_parser()
    args = parser.parse_args(args_list)
    if getattr(args, "version", False) or (not args.command):
        if args.version:
            print("dailybrief %s" % paths.version())
        else:
            parser.print_help()
        return EXIT_OK
    try:
        handler = _COMMANDS.get(args.command)
        if handler is None:
            raise CliError("未知命令：%s" % args.command)
        return handler(args, as_json)
    except _CLI_ERRORS as exc:
        if as_json:
            emit_json({"ok": False, "code": _error_code(exc), "error": str(exc)})
        else:
            print("错误：%s" % exc, file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:
        if os.environ.get("DAILYBRIEF_DEBUG") == "1":
            print(traceback.format_exc(), file=sys.stderr)
        message = "内部错误：%s：%s" % (type(exc).__name__, exc)
        if as_json:
            emit_json({"ok": False, "code": "E_INTERNAL", "error": message})
        else:
            print(message, file=sys.stderr)
        return EXIT_ERROR

if __name__ == "__main__":
    sys.exit(main())
