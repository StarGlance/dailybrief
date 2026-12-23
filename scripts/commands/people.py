"""people 命令组：关注名单的增删与启停。"""
from __future__ import annotations

import click

from commands._common import edit_config, emit, json_option, resolve_target
from domain import config_rules as config_mod


def _finish(state, info, json_flag: bool, action: str) -> None:
    payload = {"ok": True, **info}
    text = _person_text(action, info)
    emit(state, payload, text, json_flag)


def _person_text(action: str, info) -> str:
    person = info.get("person") or {}
    name = person.get("name") or info.get("identity") or ""
    mapping = {
        "added": "已添加关注：%s",
        "updated": "已更新关注：%s",
        "removed": "已删除关注：%s",
        "enabled": "已启用关注：%s",
        "disabled": "已停用关注：%s",
    }
    text = mapping.get(action, "已处理关注：%s") % name
    if info.get("zones_updated"):
        text += "（同时从 %d 个分区移除）" % info["zones_updated"]
    if info.get("notice"):
        text += "\n注意：%s" % info["notice"]
    return text


@click.group("people", invoke_without_command=True)
@click.pass_context
def people_group(ctx) -> None:
    """关注名单：add / rm / enable / disable。"""
    if ctx.invoked_subcommand is None:
        from domain import errors

        raise errors.UsageError("缺少子命令：people add|rm|enable|disable")


@people_group.command("add")
@click.option("--platform", type=click.Choice(["bilibili", "rss"]), required=True, help="平台：bilibili 或 rss")
@click.option("--name", default="", help="显示名")
@click.option("--uid", default="", help="B 站 UID")
@click.option("--url", default="", help="RSS 地址")
@json_option
@click.pass_obj
def people_add(state, platform: str, name: str, uid: str, url: str, json_flag: bool) -> None:
    """添加关注（已存在则更新名字并启用）。"""
    info = edit_config(state, lambda config: config_mod.add_person(config, platform, name=name, uid=uid, url=url))
    _finish(state, info, json_flag, info.get("action") or "added")


@people_group.command("rm")
@click.argument("target")
@json_option
@click.pass_obj
def people_rm(state, target: str, json_flag: bool) -> None:
    """删除关注（名字 / identity / UID / 链接均可）。"""

    def mutate(config):
        identity = resolve_target(config, target)
        return config_mod.remove_person(config, identity)

    info = edit_config(state, mutate)
    _finish(state, info, json_flag, "removed")


@people_group.command("enable")
@click.argument("target")
@json_option
@click.pass_obj
def people_enable(state, target: str, json_flag: bool) -> None:
    """启用关注。"""

    def mutate(config):
        identity = resolve_target(config, target)
        return config_mod.set_person_enabled(config, identity, True)

    info = edit_config(state, mutate)
    _finish(state, info, json_flag, "enabled")


@people_group.command("disable")
@click.argument("target")
@json_option
@click.pass_obj
def people_disable(state, target: str, json_flag: bool) -> None:
    """停用关注。"""

    def mutate(config):
        identity = resolve_target(config, target)
        return config_mod.set_person_enabled(config, identity, False)

    info = edit_config(state, mutate)
    _finish(state, info, json_flag, "disabled")