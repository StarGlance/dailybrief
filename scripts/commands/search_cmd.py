"""search 命令：刷新 result/全库搜索.html（逐字节比较，变化才写）。"""
from __future__ import annotations

import click

from commands._common import emit, ensure_force_allowed, json_option
from domain import errors
import cli_text
from usecases import refresh_search


@click.command("search")
@click.option("--refresh", is_flag=True, default=False, help="重建搜索页（目前唯一动作）")
@click.option("--force", is_flag=True, default=False, help="跳过菜单门禁")
@json_option
@click.pass_obj
def search_cmd(state, refresh: bool, force: bool, json_flag: bool) -> None:
    """重建 result/全库搜索.html。"""
    if not refresh:
        raise errors.UsageError("search 需要 --refresh")
    app = state.app
    with app.lock():
        ensure_force_allowed(app, force)
        config = app.repo.load()
    payload = refresh_search.refresh_page(app.repo, app.clock, force=force, config=config, lock=app.lock)
    emit(state, payload, cli_text.search_text(payload), json_flag)
