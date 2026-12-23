#!/usr/bin/env python3
"""DailyBrief 8.0.0 命令行入口（Click 唯一入口）。

输出约定：默认人类可读文本；加 `--json`（全局或子命令）输出结构化 JSON。
可预期错误统一输出 {"ok": false, "code": "E_...", "error": "..."} 并以退出码 2 结束。
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any, List, Optional

import click

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from bootstrap import build_app  # noqa: E402
from commands._common import CliState  # noqa: E402
from domain import errors  # noqa: E402
from shared import constants as C  # noqa: E402
from shared import paths  # noqa: E402
from shared.time import TimeError  # noqa: E402

DESCRIPTION = "DailyBrief 8.0.0 命令行入口（分层重构版）"
EXIT_OK = 0
EXIT_ERROR = 2

_INJECTED_APP: Any = None


@click.group(
    context_settings={"help_option_names": ["-h", "--help"]},
    invoke_without_command=True,
)
@click.option("--json", "json_flag", is_flag=True, default=False, help="输出结构化 JSON（也可写在子命令后）")
@click.option("--debug", is_flag=True, default=False, help="出错时输出调试栈（或设 DAILYBRIEF_DEBUG=1）")
@click.version_option(version=paths.version(), prog_name="dailybrief", message="dailybrief %(version)s")
@click.pass_context
def cli(ctx: click.Context, json_flag: bool, debug: bool) -> None:
    """DailyBrief：本地个人日报。先 menu，再 web-read / diff / grab / update / render，或一条 run 跑完。"""
    injected = _INJECTED_APP
    app = injected if injected is not None else build_app()
    ctx.obj = CliState(app, json_flag, debug or os.environ.get(C.DEBUG_ENV) == "1")
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())
        ctx.exit(EXIT_OK)


def _register_commands() -> None:
    from commands.check_cmd import check_cmd
    from commands.cleanup_cmd import cleanup_cmd
    from commands.diff_cmd import diff_cmd
    from commands.grab_cmd import grab_cmd
    from commands.inspect_cmd import inspect_cmd
    from commands.menu import menu_cmd
    from commands.people import people_group
    from commands.render_cmd import render_cmd
    from commands.run_cmd import run_cmd
    from commands.search_cmd import search_cmd
    from commands.settings_cmd import settings_group
    from commands.update_cmd import update_cmd
    from commands.web_read_cmd import web_read_cmd
    from commands.zones import zones_group

    for command in (
        menu_cmd,
        people_group,
        zones_group,
        settings_group,
        inspect_cmd,
        web_read_cmd,
        diff_cmd,
        grab_cmd,
        update_cmd,
        render_cmd,
        search_cmd,
        cleanup_cmd,
        check_cmd,
        run_cmd,
    ):
        cli.add_command(command)


_register_commands()


def _emit_error(payload: dict, as_json: bool, debug: bool, exc: Optional[BaseException] = None) -> None:
    if debug and exc is not None:
        traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
    if as_json:
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    message = payload.get("error") or "未知错误"
    click.echo("错误：%s" % message, err=True)
    if payload.get("must_stop"):
        click.echo("提示：先回复 1–8 选择菜单（`python3 scripts/cli.py menu --choose N`），或带 --force。", err=True)


def main(argv: Optional[List[str]] = None, app: Any = None) -> int:
    """CLI 主函数：返回退出码（0 成功，2 可预期错误，1 仅 verify_release 用）。"""
    global _INJECTED_APP
    raw_args = [str(item) for item in (sys.argv[1:] if argv is None else argv)]
    as_json = "--json" in raw_args
    debug = "--debug" in raw_args or os.environ.get(C.DEBUG_ENV) == "1"
    # 让 --json / --debug 可以写在子命令后的任何位置：统一挪到最前由根组解析
    lifted = []
    rest = []
    for item in raw_args:
        if item in ("--json", "--debug"):
            if item not in lifted:
                lifted.append(item)
        else:
            rest.append(item)
    args = lifted + rest
    previous = _INJECTED_APP
    _INJECTED_APP = app
    try:
        try:
            code = cli.main(args=args, prog_name="dailybrief", standalone_mode=False, obj=None)
            return code if isinstance(code, int) else EXIT_OK
        except click.exceptions.Exit as exc:
            return int(exc.exit_code or 0)
        except click.ClickException as exc:
            payload = {"ok": False, "code": "E_USAGE", "error": exc.format_message()}
            _emit_error(payload, as_json, debug, exc if debug else None)
            return EXIT_ERROR
        except click.Abort:
            payload = {"ok": False, "code": "E_USAGE", "error": "已取消"}
            _emit_error(payload, as_json, debug)
            return EXIT_ERROR
        except (errors.DailyBriefError, TimeError, OSError) as exc:
            payload = errors.error_payload(exc)
            _emit_error(payload, as_json, debug, exc if debug else None)
            return EXIT_ERROR
        except SystemExit as exc:  # 例如 click 内部触发的退出
            return int(exc.code or 0) if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        except Exception as exc:  # 未预期异常
            payload = {"ok": False, "code": "E_INTERNAL", "error": "内部错误：%s：%s" % (type(exc).__name__, exc)}
            _emit_error(payload, as_json, debug, exc if debug else None)
            return EXIT_ERROR
    finally:
        _INJECTED_APP = previous


if __name__ == "__main__":
    sys.exit(main())