"""grab 命令：下载/归一化头像与封面到 staging（仍不写数据库）。"""
from __future__ import annotations

import click

from commands._common import close_quietly, emit, ensure_force_allowed, json_option
import cli_text
from usecases.grab_media import grab_media


@click.command("grab")
@click.option("--run", "run_id", required=True, help="run id")
@click.option("--limit", type=int, default=None, help="本次最多下载的图片数量（默认/最大 300）")
@click.option("--subject", "subjects", multiple=True, help="只处理这些关注（身份键 / UID / 链接 / 名字，可多次）")
@click.option("--force", is_flag=True, default=False, help="跳过菜单门禁")
@json_option
@click.pass_obj
def grab_cmd(state, run_id: str, limit, subjects, force: bool, json_flag: bool) -> None:
    """阶段 3：下载图片到 staging/<run>/media（失败不阻断）。"""
    app = state.app
    with app.lock():
        ensure_force_allowed(app, force)
        config = app.repo.load()
    http = app.http()
    try:
        summary = grab_media(
            app.repo, app.staging, config, app.clock, http, app.media, run_id,
            limit=limit, subject_filter=list(subjects) or None,
            force=force, sources=app.sources,
        )
    finally:
        close_quietly(http)
    emit(state, summary, cli_text.grab_text(summary), json_flag)
