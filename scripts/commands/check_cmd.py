"""check 命令：环境与安装自检（doctor）。"""
from __future__ import annotations

import click

from commands._common import emit, json_option
import cli_text
from usecases import maintain_data


@click.command("check")
@click.option("--probe-write", is_flag=True, default=False, help="实际写入探针文件验证可写性")
@json_option
@click.pass_obj
def check_cmd(state, probe_write: bool, json_flag: bool) -> None:
    """检查 Python 版本、VERSION、配置、目录可写、快照抽样、模板、依赖、manifest。"""
    app = state.app
    result = maintain_data.check(app.repo, app.staging, app.clock, probe_write=probe_write)
    emit(state, result, cli_text.check_text(result), json_flag)
    if not result.get("ok"):
        raise click.exceptions.Exit(2)