"""cleanup 命令：删除超期日期目录与无引用封面（默认预演，--apply 才真删）。"""
from __future__ import annotations

import click

from commands._common import emit, json_option
import cli_text
from usecases import maintain_data, refresh_search as search_mod


@click.command("cleanup")
@click.option("--apply", is_flag=True, default=False, help="真正删除（默认只预演）")
@click.option("--result-days", "result_days", type=int, default=None, metavar="N", help="同时清理 result/ 中早于 N 天的历史日报页")
@json_option
@click.pass_obj
def cleanup_cmd(state, apply: bool, result_days, json_flag: bool) -> None:
    """清理：超期快照日期目录、无引用封面、过期 staging run（可选 result/ 历史页）。"""
    app = state.app
    with app.lock():
        config = app.repo.load()
        payload = maintain_data.cleanup(
            app.repo, app.staging, config, app.clock,
            apply=apply, result_days=result_days, refresh=False,
        )
    if apply:
        try:
            info = search_mod.refresh_search(app.repo, config, as_of=app.clock.today(), lock=app.lock)
            payload["search"] = {"ok": True, "name": info.get("name"), "total": info.get("total"), "bytes": info.get("bytes"), "changed": info.get("changed")}
        except Exception as exc:
            payload["search"] = {"ok": False, "error": str(exc)}
    emit(state, payload, cli_text.cleanup_text(payload, payload["dry_run"], result_days), json_flag)
