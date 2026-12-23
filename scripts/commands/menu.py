"""menu 命令：展示菜单、记录已展示（--mark-only）、记录选择（--choose N）。"""
from __future__ import annotations

import click

from commands._common import emit, json_option
from domain import config_rules as config_mod
from domain import errors, gate
from shared import paths

FORBIDDEN = ["web-read", "diff", "grab", "update", "render", "search", "run"]


def _menu_text(base) -> str:
    path = paths.references_dir(base) / "menu.md"
    try:
        return path.read_text(encoding="utf-8").strip() + "\n"
    except OSError as exc:
        raise errors.IoError("菜单文件缺失：%s" % path) from exc


@click.command("menu")
@click.option("--mark-only", is_flag=True, default=False, help="仅记录菜单已展示（等待用户回复 1–8）")
@click.option("--choose", type=int, default=None, metavar="N", help="记录用户选择的菜单编号 1–8")
@json_option
@click.pass_obj
def menu_cmd(state, mark_only: bool, choose, json_flag: bool) -> None:
    """展示 8 项菜单，或记录已展示 / 已选择。"""
    app = state.app
    if mark_only or choose is not None:
        with app.lock():
            config = app.repo.load()
            decision = gate.decide(config, mark_only=mark_only, chosen=choose, now=app.clock.now_iso())
            app.repo.save(config)
        if decision["action"] == "marked":
            payload = {
                "ok": True,
                "status": "awaiting_choice",
                "menu_version": config_mod.MENU_VERSION,
                "awaiting_choice": True,
                "choice": (config.get("onboarding") or {}).get("choice"),
            }
            text = "已记录菜单已展示，等待用户回复 1–8。"
        else:
            payload = {"ok": True, "status": "chosen", "choice": decision["choice"], "awaiting_choice": False}
            text = "已记录菜单选择：%d。" % decision["choice"]
        emit(state, payload, text, json_flag)
        return
    config = app.repo.load()
    text_menu = _menu_text(app.base)
    if not config_mod.is_onboarded(config):
        payload = {
            "ok": True,
            "status": "onboarding",
            "must_stop": True,
            "menu_version": config_mod.MENU_VERSION,
            "menu": text_menu,
            "forbidden": list(FORBIDDEN),
            "next": "先回复 1–8 选择菜单项；确认后再执行。",
        }
    elif config_mod.needs_choice(config, now_ts=gate.now_ts_of(app.clock)):
        payload = {
            "ok": True,
            "status": "awaiting_choice",
            "must_stop": True,
            "awaiting_choice": True,
            "forbidden": list(FORBIDDEN),
            "next": "请先回复 1–8 选择菜单项；确认后再执行。",
        }
    else:
        payload = {"ok": True, "status": "ready", "must_stop": False, "next": "已选择过菜单；可直接执行 web-read / run。"}
    if state.as_json or json_flag:
        emit(state, payload, None, json_flag)
    elif payload["status"] == "onboarding":
        click.echo(text_menu, nl=False)
    else:
        click.echo(payload["next"])