"""settings 命令组：修改 settings 字段。"""
from __future__ import annotations

import click

from commands._common import edit_config, emit, json_option
from domain import config_rules as config_mod
from domain import errors


@click.group("settings", invoke_without_command=True)
@click.pass_context
def settings_group(ctx) -> None:
    """设置：settings set --key K --value V。"""
    if ctx.invoked_subcommand is None:
        raise errors.UsageError("缺少子命令：settings set --key K --value V")


@settings_group.command("set")
@click.option("--key", required=True, help="设置项名称（如 每人条数 / 热榜条数 / 保留天数 / 定时.时间）")
@click.option("--value", required=True, help="新值")
@json_option
@click.pass_obj
def settings_set(state, key: str, value: str, json_flag: bool) -> None:
    """修改一个设置项（键名：%s）。"""
    info = edit_config(state, lambda config: config_mod.set_setting(config, key, value))
    payload = {"ok": True, **info}
    emit(state, payload, "已设置 %s = %s" % (info.get("key"), info.get("value")), json_flag)


settings_group.help = "设置：settings set --key K --value V（键：%s）" % "、".join(config_mod.SETTING_KEYS)