"""render 命令：生成单文件日报页，或（--target search）刷新全库搜索页。"""
from __future__ import annotations

import click

from commands._common import emit, ensure_force_allowed, json_option, validate_date_option
from domain import errors
import cli_text
from usecases import refresh_search, render_issue


@click.command("render")
@click.option("--run", "run_id", default=None, help="按已提交的 run 渲染（日期取 run 的日期）")
@click.option("--date", "page_date", default=None, metavar="YYYY-MM-DD", help="按指定日期渲染（默认今天）")
@click.option("--latest", is_flag=True, default=False, help="按最近一期日报的日期渲染")
@click.option("--target", type=click.Choice(["page", "search"]), default="page", help="page=日报页（默认），search=全库搜索页")
@click.option("--force", is_flag=True, default=False, help="跳过菜单门禁")
@json_option
@click.pass_obj
def render_cmd(state, run_id, page_date, latest: bool, target: str, force: bool, json_flag: bool) -> None:
    """阶段 5：从快照（或已提交 run）渲染 result/<日期>-第N期.html。"""
    app = state.app
    page_date = validate_date_option(page_date)
    if target == "search" and (run_id or page_date or latest):
        raise errors.UsageError("--target search 不能与 --run / --date / --latest 同用")
    if latest and (run_id or page_date):
        raise errors.UsageError("--latest 不能与 --run / --date 同用")
    if run_id:
        try:
            from shared import paths
            paths.validate_run_id(run_id)
        except Exception as exc:
            raise errors.UsageError(str(exc)) from exc
    with app.lock():
        ensure_force_allowed(app, force)
        config = app.repo.load()
    if target == "search":
        payload = refresh_search.refresh_page(app.repo, app.clock, force=force, config=config, lock=app.lock)
        text = cli_text.search_text(payload)
    else:
        payload = render_issue.render_page(
            app.repo, app.clock, config, run_id=run_id, page_date=page_date,
            latest=latest, force=force, load_commit=app.staging.read_commit,
            load_meta=app.staging.read_meta, lock=app.lock,
        )
        text = cli_text.render_text(payload)
    emit(state, payload, text, json_flag)
