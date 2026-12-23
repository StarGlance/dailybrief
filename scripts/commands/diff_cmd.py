"""diff 命令：对比最新快照并规划本次要写的快照（写 staging diff.json）。"""
from __future__ import annotations

import click

from commands._common import emit, json_option
import cli_text
from usecases.compute_diff import compute_diff


@click.command("diff")
@click.option("--run", "run_id", required=True, help="web-read 生成的 run id")
@json_option
@click.pass_obj
def diff_cmd(state, run_id: str, json_flag: bool) -> None:
    """阶段 2：计算新增/变化，规划 K 期号与是否同内容覆盖。"""
    app = state.app
    with app.lock():
        config = app.repo.load()
        summary = compute_diff(app.repo, app.staging, config, app.clock, run_id)
    emit(state, summary, cli_text.diff_text(summary), json_flag)