"""update 命令：提交（commit journal，可恢复、幂等）。"""
from __future__ import annotations

import click

from commands._common import emit, json_option
import cli_text
from usecases.commit_update import commit_update


@click.command("update")
@click.option("--run", "run_id", required=True, help="run id")
@json_option
@click.pass_obj
def update_cmd(state, run_id: str, json_flag: bool) -> None:
    """阶段 4：校验基线 → 写 journal → 写入数据库/媒体/state → 清理。"""
    app = state.app
    with app.lock():
        config = app.repo.load()
        summary = commit_update(app.repo, app.staging, config, app.clock, run_id, journal_mod=app.journal, atomic=app.atomic)
    emit(state, summary, cli_text.update_text(summary), json_flag)