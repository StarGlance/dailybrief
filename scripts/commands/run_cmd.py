"""run 命令：一步完成抓取 → 对比 → 下载图片 → 提交 → 渲染。"""
from __future__ import annotations

import click

from commands._common import close_quietly, emit, ensure_force_allowed, json_option, validate_date_option
import cli_text
from usecases.run_today import run_all


@click.command("run")
@click.option("--date", "page_date", default=None, metavar="YYYY-MM-DD", help="页面日期（默认今天）")
@click.option("--subject", "subjects", multiple=True, help="只处理这些关注，可多次")
@click.option("--limit", type=int, default=None, help="本次最多下载的图片数量（默认/最大 300）")
@click.option("--force", is_flag=True, default=False, help="跳过菜单门禁")
@json_option
@click.pass_obj
def run_cmd(state, page_date, subjects, limit, force: bool, json_flag: bool) -> None:
    """一键：web-read → diff → grab → update → render。"""
    app = state.app
    page_date = validate_date_option(page_date)
    with app.lock():
        ensure_force_allowed(app, force)
        config = app.repo.load()
        state_data = app.repo.load_state_checked()
        baseline = app.repo.store_baseline()
    http = app.http()
    try:
        result = run_all(
            app.repo, app.staging, config, state_data, app.clock, http, app.media,
            sources=app.sources, journal=app.journal, atomic=app.atomic,
            page_date=page_date, subject_args=list(subjects) or None,
            limit=limit, force=force, lock=app.lock, store_baseline=baseline,
        )
    finally:
        close_quietly(http)
    emit(state, result, cli_text.run_text(result), json_flag)
