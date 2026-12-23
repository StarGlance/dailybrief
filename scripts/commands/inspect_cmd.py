"""inspect 命令：只读查看状态 / 配置 / 名单 / 分区 / 定时 / 日期清单。"""
from __future__ import annotations

import click

from commands._common import emit, json_option
from domain import errors
from usecases import inspect_data
import cli_text


@click.command("inspect")
@click.option("--what", "what", type=click.Choice(["status", "config", "people", "zones", "schedule", "list"]), required=True, help="查看对象")
@click.option("--days", type=int, default=None, help="（list）最近 N 天")
@click.option("--month", default=None, metavar="YYYY-MM", help="（list）指定月份，默认本月")
@json_option
@click.pass_obj
def inspect_cmd(state, what: str, days, month, json_flag: bool) -> None:
    """只读查看：status / config / people / zones / schedule / list。"""
    app = state.app
    if what != "list" and (days is not None or month is not None):
        raise errors.UsageError("--days / --month 只用于 --what list")
    if what == "status":
        payload = inspect_data.status_payload(app.repo)
        text = cli_text.show_status_text(payload)
    elif what == "config":
        payload = inspect_data.config_payload(app.repo)
        text = cli_text.show_config_text(payload["config"])
    elif what == "people":
        payload = inspect_data.people_payload(app.repo)
        text = cli_text.show_people_text(payload["people"])
    elif what == "zones":
        payload = inspect_data.zones_payload(app.repo)
        text = cli_text.show_zones_text(payload["zones"])
    elif what == "schedule":
        payload = inspect_data.schedule_payload(app.repo)
        text = cli_text.show_schedule_text(payload)
    else:
        payload = inspect_data.inventory(app.repo, days=days, month=month, today=app.clock.today())
        text = cli_text.list_text(payload["label"], payload)
    emit(state, payload, text, json_flag)