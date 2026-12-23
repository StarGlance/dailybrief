"""命令层公共工具：JSON 输出开关、统一输出、配置编辑加锁。"""
from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, Optional

import click

from domain import config_rules as config_mod
from domain import errors
from shared import constants as C


class CliState:
    def __init__(self, app: Any, as_json: bool = False, debug: bool = False):
        self.app = app
        self.as_json = bool(as_json)
        self.debug = bool(debug)


def json_option(func: Callable) -> Callable:
    return click.option("--json", "json_flag", is_flag=True, default=False, help="输出结构化 JSON")(func)


def emit(state: CliState, payload: Dict[str, Any], text: Optional[str] = None, json_flag: bool = False) -> None:
    if state.as_json or json_flag:
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if text is not None:
        click.echo(text)


def ensure_force_allowed(app: Any, force: bool) -> None:
    """新目录的 --force 必须同时有显式环境确认，防止 Skill 自动绕过首启菜单。"""
    if force and not app.repo.config_exists() and os.environ.get(C.FORCE_ENV) != "1":
        raise errors.GateError(
            "新目录不能仅凭 --force 跳过菜单；请先执行 menu --choose N。确需自动跳过时，同时设置 %s=1" % C.FORCE_ENV,
            must_stop=True,
        )


def edit_config(state: CliState, mutate: Callable[[Dict[str, Any]], Dict[str, Any]]) -> Dict[str, Any]:
    """加锁 → 读 config → 修改 → 校验 → 保存；返回修改结果。"""
    app = state.app
    with app.lock():
        config = app.repo.load()
        info = mutate(config)
        app.repo.save(config)
    return info


def resolve_target(config: Dict[str, Any], raw: str) -> str:
    identity = config_mod.resolve_person_any(config, raw)
    if not identity:
        raise errors.ConfigError("找不到这个关注：%s" % str(raw)[:60])
    return identity


def validate_date_option(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    from shared import paths

    try:
        return paths.validate_date_name(value)
    except paths.PathError as exc:
        raise errors.UsageError(str(exc)) from exc


def close_quietly(client: Any) -> None:
    if client is not None and hasattr(client, "close"):
        try:
            client.close()
        except Exception:
            pass