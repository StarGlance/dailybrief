"""web-read 命令：抓取写入 staging（不碰数据库、不渲染）。"""
from __future__ import annotations

import json

import click

from commands._common import close_quietly, emit, ensure_force_allowed, json_option
import cli_text
from usecases.web_read import web_read


@click.command("web-read")
@click.option("--dry-run", is_flag=True, default=False, help="只列出将抓取的对象，不联网、不建 staging")
@click.option("--subject", "subjects", multiple=True, help="只抓这些关注（名字 / identity），可多次")
@click.option("--stdout", is_flag=True, default=False, help="抓取结果只打印到标准输出，不创建 staging")
@click.option("--force", is_flag=True, default=False, help="跳过菜单门禁（仅限已确认的场景）")
@json_option
@click.pass_obj
def web_read_cmd(state, dry_run: bool, subjects, stdout: bool, force: bool, json_flag: bool) -> None:
    """阶段 1：按配置抓取，写入 staging/<run>/web.json。"""
    app = state.app
    if dry_run or stdout:
        # 纯读路径连 .dailybrief.lock 也不创建；底层配置/状态均为原子写。
        ensure_force_allowed(app, force)
        config = app.repo.load()
        state_data = app.repo.load_state_checked()
        baseline = None if (dry_run or stdout) else app.repo.store_baseline()
    else:
        with app.lock():
            ensure_force_allowed(app, force)
            config = app.repo.load()
            state_data = app.repo.load_state_checked()
            baseline = app.repo.store_baseline()
    http = None if dry_run else app.http()
    try:
        summary = web_read(
            app.repo, app.staging, config, state_data, app.clock, http,
            subject_args=list(subjects) or None, dry_run=dry_run, force=force,
            sources=app.sources, persist=not stdout, store_baseline=baseline,
        )
    finally:
        close_quietly(http)
    if stdout and not dry_run:
        click.echo(json.dumps(summary["web"], ensure_ascii=False, indent=2))
        return
    emit(state, summary, cli_text.web_read_text(summary), json_flag)
