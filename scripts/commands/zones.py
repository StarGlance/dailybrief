"""zones 命令组：分区的新建、重命名、删除、加减成员。"""
from __future__ import annotations

import click

from commands._common import edit_config, emit, json_option
from domain import config_rules as config_mod
from domain import errors


def _text(action: str, info) -> str:
    if action == "zone-added":
        return "已添加分区：%s" % info.get("zone")
    if action == "zone-renamed":
        return "已重命名分区：%s → %s" % (info.get("from"), info.get("to"))
    if action == "zone-removed":
        return "已删除分区：%s" % info.get("zone")
    if action == "zone-assigned":
        return "已向分区 %s 添加 %d 位成员" % (info.get("zone"), len(info.get("added") or []))
    if action == "zone-unassigned":
        return "已从分区 %s 移除 %d 位成员" % (info.get("zone"), len(info.get("removed") or []))
    return "已处理分区"


def _finish(state, info, json_flag: bool) -> None:
    emit(state, {"ok": True, **info}, _text(str(info.get("action") or ""), info), json_flag)


@click.group("zones", invoke_without_command=True)
@click.pass_context
def zones_group(ctx) -> None:
    """分区：add / rm / rename / assign / unassign。"""
    if ctx.invoked_subcommand is None:
        raise errors.UsageError("缺少子命令：zones add|rm|rename|assign|unassign")


@zones_group.command("add")
@click.argument("name")
@click.option("--member", "members", multiple=True, help="加入分区的成员（可多次）")
@json_option
@click.pass_obj
def zones_add(state, name: str, members, json_flag: bool) -> None:
    """新建分区，可同时指定成员。"""
    info = edit_config(state, lambda config: config_mod.add_zone(config, name, list(members) or None))
    _finish(state, info, json_flag)


@zones_group.command("rm")
@click.argument("name")
@json_option
@click.pass_obj
def zones_rm(state, name: str, json_flag: bool) -> None:
    """删除分区（不影响关注名单）。"""
    info = edit_config(state, lambda config: config_mod.remove_zone(config, name))
    _finish(state, info, json_flag)


@zones_group.command("rename")
@click.argument("name")
@click.argument("new_name")
@json_option
@click.pass_obj
def zones_rename(state, name: str, new_name: str, json_flag: bool) -> None:
    """重命名分区。"""
    info = edit_config(state, lambda config: config_mod.rename_zone(config, name, new_name))
    _finish(state, info, json_flag)


@zones_group.command("assign")
@click.argument("name")
@click.option("--member", "members", multiple=True, required=True, help="要加入的成员（可多次）")
@json_option
@click.pass_obj
def zones_assign(state, name: str, members, json_flag: bool) -> None:
    """向分区添加成员。"""
    info = edit_config(state, lambda config: config_mod.assign_zone(config, name, list(members)))
    _finish(state, info, json_flag)


@zones_group.command("unassign")
@click.argument("name")
@click.option("--member", "members", multiple=True, required=True, help="要移除的成员（可多次）")
@json_option
@click.pass_obj
def zones_unassign(state, name: str, members, json_flag: bool) -> None:
    """从分区移除成员。"""
    info = edit_config(state, lambda config: config_mod.unassign_zone(config, name, list(members)))
    _finish(state, info, json_flag)