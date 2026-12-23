"""集成测试：CLI 全链路（门禁→配置→抓取→diff→grab→update→render→search→cleanup→check→run）与异常路径。"""
from __future__ import annotations

import json
import os
import contextlib
import subprocess
import sys
from pathlib import Path

import pytest
import support
from adapters import commit_journal as journal_mod
from adapters import images_pillow
from adapters.json_repository import JsonRepository
from domain import config_rules, errors, snapshot_rules
from adapters.sources import bilibili, douyin
from domain.errors import DatabaseError
from ports.http import HttpError, HttpStatusError
from shared import paths
from usecases import inspect_data


def cfg(app, **kw):
    return support.seed_config(app.repo, **kw)


def _fail_http(urls):
    http = support.standard_http()
    for url in urls:
        http.fail(url, HttpError("模拟网络错误"))
    return http


# ---------------- 门禁 / menu ----------------

def test_gate_blocks_until_menu_chosen(app):
    for args in (
        ("web-read", "--json"),
        ("web-read", "--dry-run", "--json"),
        ("run", "--json"),
        ("render", "--json"),
        ("search", "--refresh", "--json"),
    ):
        code, payload, _ = support.run_cli(app, *args)
        assert code == 2 and payload["code"] == "E_GATE" and payload.get("must_stop") is True, args

    code, payload, out = support.run_cli(app, "menu", "--json")
    assert code == 0 and payload["status"] == "onboarding" and payload["must_stop"] is True
    assert "1｜" in payload["menu"] and "回数字继续" in payload["menu"]
    assert "web-read" in payload["forbidden"]

    code, payload, out = support.run_cli(app, "menu")
    assert code == 0 and "1｜" in out and "8｜" in out

    code, payload, _ = support.run_cli(app, "menu", "--mark-only", "--json")
    assert code == 0 and payload["status"] == "awaiting_choice" and payload["awaiting_choice"] is True
    code, payload, _ = support.run_cli(app, "menu", "--json")
    assert code == 0 and payload["status"] == "awaiting_choice" and payload["must_stop"] is True
    code, payload, _ = support.run_cli(app, "web-read", "--json")
    assert code == 2 and payload["code"] == "E_GATE"
    code, payload, _ = support.run_cli(app, "menu", "--mark-only", "--choose", "1", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "menu", "--choose", "0", "--json")
    assert code == 0 and payload["choice"] == 8 and payload["awaiting_choice"] is False
    code, payload, out = support.run_cli(app, "menu", "--json")
    assert code == 0 and payload["status"] == "ready" and payload["must_stop"] is False
    code, payload, _ = support.run_cli(app, "web-read", "--dry-run", "--json")
    assert code == 0 and payload["dry_run"] is True


def test_gate_force_and_ttl_expiry(app, clock):
    code, payload, _ = support.run_cli(app, "menu", "--mark-only", "--json")
    assert code == 0
    code, payload, _ = support.run_cli(app, "web-read", "--dry-run", "--force", "--json")
    assert code == 0 and payload["dry_run"] is True
    clock.advance(31 * 60)
    code, payload, _ = support.run_cli(app, "web-read", "--dry-run", "--json")
    assert code == 0 and payload["ok"] is True  # 30 分钟未选则自动放行，避免卡死定时任务


def test_gate_invalid_choice_is_config_error(app):
    code, payload, _ = support.run_cli(app, "menu", "--choose", "9", "--json")
    assert code == 2 and payload["code"] == "E_CONFIG"
    code, payload, _ = support.run_cli(app, "menu", "--choose", "abc", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"


# ---------------- 配置编辑 / inspect ----------------

def test_people_zones_settings_commands_and_inspect(app):
    cfg(app, onboarded=False)
    code, payload, _ = support.run_cli(app, "people", "add", "--platform", "bilibili", "--name", "UP甲", "--uid", "112200", "--json")
    assert code == 0 and payload["action"] == "added" and payload["person"]["name"] == "UP甲"
    code, payload, _ = support.run_cli(app, "people", "add", "--platform", "rss", "--name", "订阅", "--url", "https://example.com/feed.xml", "--json")
    assert code == 0 and payload["action"] == "added"
    code, payload, _ = support.run_cli(app, "people", "add", "--platform", "rss", "--name", "订阅改名", "--url", "https://example.com/feed.xml", "--json")
    assert code == 0 and payload["action"] == "updated" and payload["person"]["name"] == "订阅改名"
    code, payload, _ = support.run_cli(app, "people", "disable", "订阅改名", "--json")
    assert code == 0 and payload["action"] == "disabled"
    code, payload, _ = support.run_cli(app, "people", "enable", "订阅改名", "--json")
    assert code == 0 and payload["action"] == "enabled"
    code, payload, _ = support.run_cli(app, "people", "rm", "不存在", "--json")
    assert code == 2 and payload["code"] == "E_CONFIG"
    code, payload, _ = support.run_cli(app, "people", "add", "--platform", "rss", "--name", "坏", "--url", "ftp://x", "--json")
    assert code == 2 and payload["code"] == "E_CONFIG"

    code, payload, _ = support.run_cli(app, "zones", "add", "游戏", "--member", "UP甲", "--json")
    assert code == 0 and payload["action"] == "zone-added" and payload["members"] == ["bilibili:112200"]
    code, payload, _ = support.run_cli(app, "zones", "add", "游戏", "--json")
    assert code == 2 and payload["code"] == "E_CONFIG"
    code, payload, _ = support.run_cli(app, "zones", "assign", "游戏", "--member", "订阅改名", "--json")
    assert code == 0 and payload["added"] == ["rss:example-com-6904f1c4"]
    code, payload, _ = support.run_cli(app, "zones", "rename", "游戏", "游戏区", "--json")
    assert code == 0 and payload["from"] == "游戏" and payload["to"] == "游戏区"
    code, payload, _ = support.run_cli(app, "zones", "unassign", "游戏区", "--member", "订阅改名", "--json")
    assert code == 0 and payload["removed"] == ["rss:example-com-6904f1c4"]
    code, payload, _ = support.run_cli(app, "zones", "rm", "不存在", "--json")
    assert code == 2 and payload["code"] == "E_CONFIG"

    code, payload, _ = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "12", "--json")
    assert code == 0 and payload["value"] == 12
    code, payload, _ = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "99", "--json")
    assert code == 2 and payload["code"] == "E_CONFIG"
    code, payload, _ = support.run_cli(app, "settings", "set", "--key", "不存在", "--value", "1", "--json")
    assert code == 2 and payload["code"] == "E_CONFIG"
    code, payload, _ = support.run_cli(app, "settings", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "zones", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "people", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"

    code, payload, _ = support.run_cli(app, "inspect", "--what", "config", "--json")
    assert code == 0 and payload["config"]["settings"]["热榜条数"] == 12
    code, payload, _ = support.run_cli(app, "inspect", "--what", "people", "--json")
    assert code == 0 and payload["count"] == 2 and payload["people"][0]["identity"] == "bilibili:112200"
    code, payload, out = support.run_cli(app, "inspect", "--what", "people")
    assert code == 0 and "UP甲" in out
    code, payload, _ = support.run_cli(app, "inspect", "--what", "zones", "--json")
    assert code == 0 and payload["count"] == 1 and payload["zones"][0]["name"] == "游戏区"
    code, payload, out = support.run_cli(app, "inspect", "--what", "zones")
    assert code == 0 and "游戏区" in out
    code, payload, _ = support.run_cli(app, "inspect", "--what", "schedule", "--json")
    assert code == 0 and payload["auto_install"] is False and "scripts/cli.py run" in payload["cron"] and "schtasks" in payload["schtasks"]
    when, cron, schtasks, warnings = inspect_data._schedule_commands("08:00", "/opt/My Skill", "python3")
    assert when == "08:00" and "cd '/opt/My Skill'" in cron and "scripts/cli.py run" in cron
    assert "cmd /c cd /d \\\"/opt/My Skill\\\"" in schtasks and "scripts\\cli.py run" in schtasks and "/F" in schtasks
    assert warnings and not inspect_data._schedule_commands("08:00", "/opt/dailybrief", "python3")[3]
    code, payload, out = support.run_cli(app, "inspect", "--what", "schedule")
    assert code == 0 and "cron" in out
    code, payload, _ = support.run_cli(app, "inspect", "--what", "status", "--json")
    assert code == 0 and payload["snapshots"] == 0 and payload["people"] == 2
    code, payload, out = support.run_cli(app, "inspect", "--what", "status")
    assert code == 0 and "上次抓取" in out
    code, payload, _ = support.run_cli(app, "inspect", "--what", "list", "--json")
    assert code == 0 and payload["days"] == 0 and payload["rows"] == []
    code, payload, _ = support.run_cli(app, "inspect", "--what", "status", "--days", "3", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "inspect", "--what", "list", "--month", "2026/06", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "inspect", "--what", "list", "--days", "0", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "inspect", "--what", "list", "--days", "2", "--month", "2026-06", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"


# ---------------- 全链路 ----------------

def test_full_pipeline_json_steps(app, clock):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, summary, _ = support.run_cli(app, "web-read", "--dry-run", "--json")
    assert code == 0 and [t["key"] for t in summary["targets"]] == ["hot", "bilibili:112200", "rss:example-com-6904f1c4"]

    code, web, _ = support.run_cli(app, "web-read", "--json")
    assert code == 0 and web["stats"]["ok"] == 3 and web["stats"]["failed"] == 0 and web["stats"]["items"] == 10
    run_id = web["run"]
    meta = app.staging.read_meta(run_id)
    assert meta["selection_mode"] == "full" and meta["gate_epoch"] and meta["expires_at"].endswith("+08:00")
    runs_before_stdout = app.staging.list_runs()
    assert web["mode"] == "full" and web["include_hot"] is True
    assert web["hot"] == {"status": "ok", "items": 4, "error": ""}
    assert [row["status"] for row in web["subjects"]] == ["ok", "ok"]

    code, stdout_payload, out = support.run_cli(app, "web-read", "--stdout", "--force")
    assert code == 0
    parsed = json.loads(out)
    assert parsed["stats"]["ok"] == 3 and parsed["run_id"] != run_id
    assert app.staging.list_runs() == runs_before_stdout  # --stdout 不落 meta/web，也不建 run

    code, diff, _ = support.run_cli(app, "diff", "--run", run_id, "--json")
    assert code == 0 and diff["totals"] == {"subjects": 3, "snapshots": 3, "overwritten": 0, "new_snapshots": 3, "new_items": 10, "items": 10, "errors": 0}
    assert all(row["snapshot"].endswith("/001.json") for row in diff["planned"])

    code, grab, _ = support.run_cli(app, "grab", "--run", run_id, "--json")
    assert code == 0 and grab["stats"]["downloaded"] == 3 and grab["stats"]["failed"] == 0 and grab["stats"]["media"] == 1
    assert grab["stats"]["subjects"] == 2 and grab["stats"]["items"] == 3

    code, update, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 0 and update["phase"] == "committed" and update["snapshots_written"] == 3 and update["media_written"] >= 2
    assert set(update["state"]) == {"written", "last_fetch_at", "people_cursor", "subjects"}
    assert update["state"]["written"] is True and update["state"]["last_fetch_at"] == "2026-06-10T08:00:00+08:00"
    assert isinstance(update["state"]["people_cursor"], int) and isinstance(update["state"]["subjects"], int)
    code, again, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 0 and again["already_committed"] is True and again["phase"] == "committed"
    assert again["state"] == update["state"] and "resumed_from" not in again

    code, page, _ = support.run_cli(app, "render", "--run", run_id, "--json")
    assert code == 0 and page["name"] == "2026-06-10-第1期.html" and page["items"] >= 8 and page["covers"] >= 1 and page["run"] == run_id
    assert page["bytes"] > 30000 and Path(page["file"]).is_file()
    assert page["empty"] is False and page["date"] == "2026-06-10"

    code, page2, _ = support.run_cli(app, "render", "--latest", "--json")
    assert code == 0 and page2["name"] == "2026-06-10-第2期.html" and page2["sequence"] == 2
    code, page3, out = support.run_cli(app, "render")
    assert code == 0 and "result/2026-06-10-第3期.html" in out

    code, search, _ = support.run_cli(app, "search", "--refresh", "--json")
    assert code == 0 and search["changed"] is True and search["name"] == "全库搜索.html" and search["total"] == 10
    code, search2, _ = support.run_cli(app, "search", "--refresh", "--json")
    assert code == 0 and search2["changed"] is False
    code, search3, out = support.run_cli(app, "search", "--refresh")
    assert code == 0 and "全库搜索.html" in out
    code, bad, _ = support.run_cli(app, "search", "--json")
    assert code == 2 and bad["code"] == "E_USAGE"

    code, inv, _ = support.run_cli(app, "inspect", "--what", "list", "--json")
    assert code == 0 and inv["days"] == 1 and inv["items"] == 10 and inv["retention_days"] == 30
    assert inv["rows"][0]["sources"] == ["抖音热榜", "B站", "RSS"]
    code, inv2, _ = support.run_cli(app, "inspect", "--what", "list", "--month", "2026-06", "--json")
    assert code == 0 and inv2["days"] == 1
    code, inv3, _ = support.run_cli(app, "inspect", "--what", "list", "--days", "5", "--json")
    assert code == 0 and inv3["days"] == 1
    code, inv4, out = support.run_cli(app, "inspect", "--what", "list")
    assert code == 0 and "2026-06-10" in out

    code, status, _ = support.run_cli(app, "inspect", "--what", "status", "--json")
    assert code == 0 and status["snapshots"] == 3 and status["dates"] == ["2026-06-10"] and len(status["pages"]) == 3
    assert status["last_fetch_at"] == "2026-06-10T08:00:00+08:00"

    code, cleanup_payload, out = support.run_cli(app, "cleanup", "--json")
    assert code == 0 and cleanup_payload["dry_run"] is True and cleanup_payload["prune"]["removed"] == []
    assert cleanup_payload["keep_from"] == "2026-05-12"
    code, cleanup_apply, out = support.run_cli(app, "cleanup", "--apply", "--json")
    assert code == 0 and cleanup_apply["dry_run"] is False and cleanup_apply["search"]["ok"] is True
    code, cleanup_text_out, out = support.run_cli(app, "cleanup")
    assert code == 0 and "预演" in out


def test_text_outputs_for_steps(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, _, out = support.run_cli(app, "web-read")
    assert code == 0 and "web-read 完成" in out and "下一步" in out
    runs = app.staging.list_runs()
    assert len(runs) == 1
    run_id = runs[0]
    code, diff, out = support.run_cli(app, "diff", "--run", run_id)
    assert code == 0 and "diff 完成" in out
    code, grab, out = support.run_cli(app, "grab", "--run", run_id)
    assert code == 0 and "grab 完成" in out
    code, update, out = support.run_cli(app, "update", "--run", run_id)
    assert code == 0 and "update 完成" in out and "phase=committed" in out
    code, update2, out = support.run_cli(app, "update", "--run", run_id)
    assert code == 0 and "已提交过" in out and "从断点恢复" not in out
    code, page, out = support.run_cli(app, "render", "--run", run_id)
    assert code == 0 and "已生成单文件" in out
    code, dry, out = support.run_cli(app, "web-read", "--dry-run")
    assert code == 0 and "dry-run" in out and "抖音热榜" in out


def test_run_one_shot_and_repeat_dedup(app, clock):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, first, out = support.run_cli(app, "run", "--json")
    assert code == 0 and first["ok"] is True and first["render"]["name"] == "2026-06-10-第1期.html"
    assert first["web"]["stats"]["ok"] == 3 and first["diff"]["new_items"] == 10 and first["update"]["phase"] == "committed"
    assert first["partial"] is False
    clock.advance(3600)
    code, second, _ = support.run_cli(app, "run", "--json")
    assert code == 0 and second["diff"]["new_items"] == 0 and second["diff"]["totals"]["overwritten"] == 3
    assert second["render"]["name"] == "2026-06-10-第2期.html"
    code, third, out = support.run_cli(app, "run")
    assert code == 0 and "一键 run 完成" in out and "第3期" in out

    code, sub, _ = support.run_cli(app, "run", "--subject", "UP甲", "--date", "2026-06-11", "--json")
    assert code == 0 and sub["web"]["stats"]["subjects"] == 1 and sub["date"] == "2026-06-11"
    assert sub["render"]["name"] == "2026-06-11-第1期.html"
    code, bad, _ = support.run_cli(app, "run", "--subject", "不存在", "--json")
    assert code == 2 and bad["code"] == "E_USAGE"
    code, bad, _ = support.run_cli(app, "run", "--date", "2026-6-11", "--json")
    assert code == 2 and bad["code"] == "E_USAGE"


def test_run_with_subject_filter_ignores_hot(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, web, _ = support.run_cli(app, "web-read", "--subject", "订阅", "--json")
    assert code == 0 and web["mode"] == "subject" and web["include_hot"] is False
    assert [row["key"] for row in web["subjects"]] == ["rss:example-com-6904f1c4"]
    code, dry, _ = support.run_cli(app, "web-read", "--dry-run", "--subject", "不存在", "--json")
    assert code == 2 and dry["code"] == "E_USAGE"
    code, disabled, _ = support.run_cli(app, "people", "disable", "订阅", "--json")
    code, dry2, _ = support.run_cli(app, "web-read", "--dry-run", "--subject", "订阅", "--json")
    assert code == 2 and dry2["code"] == "E_USAGE"


def test_grab_subject_filter_accepts_uid_and_rss_url(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, web, _ = support.run_cli(app, "web-read", "--json")
    assert code == 0
    run_id = web["run"]
    assert support.run_cli(app, "diff", "--run", run_id, "--json")[0] == 0
    code, by_uid, _ = support.run_cli(app, "grab", "--run", run_id, "--subject", "112200", "--json")
    assert code == 0 and [row["key"] for row in by_uid["subjects_detail"]] == ["bilibili:112200"]
    code, by_url, _ = support.run_cli(app, "grab", "--run", run_id, "--subject", "https://example.com/feed.xml", "--json")
    assert code == 0 and [row["key"] for row in by_url["subjects_detail"]] == ["rss:example-com-6904f1c4"]


def test_grab_dedups_cover_urls_and_falls_back_to_original_image(app):
    cfg(app, people=[{"platform": "bilibili", "name": "UP甲", "uid": "112200", "enabled": True}], zones=[])
    http = support.standard_http()
    duplicate_url = "https://i0.hdslb.com/bfs/archive/dup.jpg"
    thumb_url = bilibili.thumbnail_url(duplicate_url, "cover")
    http.add("https://api.bilibili.com/x/space/arc/search", {
        "code": 0,
        "data": {"list": {"vlist": [
            {"bvid": "BV1dup", "title": "重复封面一", "description": "简介", "pubdate": 1765000000, "pic": duplicate_url, "author": "UP甲"},
            {"bvid": "BV2dup", "title": "重复封面二", "description": "简介", "pubdate": 1765100000, "pic": duplicate_url, "author": "UP甲"},
        ]}},
    })
    http.fail(thumb_url, HttpError("模拟缩略图 404"))
    app.http_factory = lambda: http
    code, web, _ = support.run_cli(app, "web-read", "--json")
    assert code == 0
    run_id = web["run"]
    assert support.run_cli(app, "diff", "--run", run_id, "--json")[0] == 0
    code, grab, _ = support.run_cli(app, "grab", "--run", run_id, "--json")
    assert code == 0 and grab["stats"]["downloaded"] == 1 and grab["stats"]["failed"] == 0 and grab["stats"]["items"] == 2
    assert http.calls.count(thumb_url) == 1 and http.calls.count(duplicate_url) == 1
    batch = app.staging.read_batch(run_id)
    assert len(batch["items"]) == 2 and all(row["cover_file"] and row["status"] == "ok" for row in batch["items"])
    assert batch["items"][0]["cover_file"] == batch["items"][1]["cover_file"]
    assert thumb_url in batch["urls"]


def test_all_sources_fail_keeps_run_and_no_render(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    app.http_factory = lambda: _fail_http([douyin.HOT_URL, "https://api.bilibili.com/x/space/arc/search", "https://api.bilibili.com/x/space/acc/info", "https://example.com/feed.xml"])
    code, payload, out = support.run_cli(app, "web-read", "--json")
    assert code == 2 and payload["code"] == "E_FETCH_ALL" and payload["run"] and payload["detail"]["stats"]["all_failed"] is True
    assert app.staging.exists(payload["run"]) and app.staging.has_stage(payload["run"], "web")
    assert app.repo.issue_files() == []
    code, payload2, out = support.run_cli(app, "run", "--json")
    assert code == 2 and payload2["code"] == "E_FETCH_ALL"
    assert app.repo.issue_files() == [] and app.repo.load_state_checked()["last_fetch_at"] == ""


def test_partial_failure_continues_and_marks_error(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    http = support.standard_http()
    http.fail("https://example.com/feed.xml", HttpStatusError(503, "https://example.com/feed.xml"))
    app.http_factory = lambda: http
    code, result, _ = support.run_cli(app, "run", "--json")
    assert code == 0 and result["partial"] is True
    assert result["web"]["stats"]["ok"] == 2 and result["web"]["stats"]["failed"] == 1
    error_rows = [row for row in result["web"]["subjects"] if row["status"] == "error"]
    assert error_rows and "503" in error_rows[0]["error"]
    assert result["update"]["phase"] == "committed" and result["diff"]["totals"]["snapshots"] == 2
    assert result["render"]["items"] >= 5
    assert app.repo.issue_files()


def test_empty_results_are_not_errors(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    http = support.standard_http()
    http.add(douyin.HOT_URL, {"status_code": 0, "active_time": support.beijing_now_text(), "word_list": []})
    http.add("https://api.bilibili.com/x/space/arc/search", (support.FIX / "bilibili.empty.json").read_bytes())
    http.add("https://api.bilibili.com/x/space/acc/info", b'{"code":0,"data":{"face":""}}')
    http.add("https://example.com/feed.xml", '<?xml version="1.0"?><rss version="2.0"><channel><title>空</title></channel></rss>'.encode("utf-8"), content_type="application/rss+xml")
    app.http_factory = lambda: http
    code, web, _ = support.run_cli(app, "web-read", "--json")
    assert code == 0 and web["empty"] is True and web["stats"]["items"] == 0 and web["stats"]["all_failed"] is False
    run_id = web["run"]
    code, diff, _ = support.run_cli(app, "diff", "--run", run_id, "--json")
    assert code == 0 and diff["totals"]["snapshots"] == 0 and diff["totals"]["new_items"] == 0
    code, grab, _ = support.run_cli(app, "grab", "--run", run_id, "--json")
    assert code == 0 and grab["stats"]["downloaded"] == 0
    code, update, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 0 and update["phase"] == "committed" and update["snapshots_written"] == 0
    code, page, _ = support.run_cli(app, "render", "--date", "2026-06-10", "--json")
    assert code == 0 and page["empty"] is True and page["items"] == 0


# ---------------- 过期 / 陈旧 / 锁 / 断点恢复 ----------------

def test_run_stale_after_config_change_and_db_change(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, web, _ = support.run_cli(app, "web-read", "--json")
    run_id = web["run"]
    code, _, _ = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "8", "--json")
    code, payload, _ = support.run_cli(app, "diff", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_RUN_STALE"

    code, web2, _ = support.run_cli(app, "web-read", "--json")
    run2 = web2["run"]
    code, diff2, _ = support.run_cli(app, "diff", "--run", run2, "--json")
    assert code == 0
    code, grab2, _ = support.run_cli(app, "grab", "--run", run2, "--json")
    assert code == 0
    # 外部写入快照 → 数据库基线变化 → update 必须拒绝
    snap = snapshot_rules.build_snapshot_payload("douyin_hot", "hot", "抖音热榜", [support.golden_item("x", "douyin_hot", "2026-06-09", 10)], "2026-06-09T08:00:00+08:00")
    app.repo.write_snapshot_rel("database/热榜/2026-06-09/001.json", snap)
    code, payload, _ = support.run_cli(app, "update", "--run", run2, "--json")
    assert code == 2 and payload["code"] == "E_RUN_STALE"
    code, payload, _ = support.run_cli(app, "diff", "--run", run2, "--json")
    assert code == 2 and payload["code"] == "E_RUN_STALE"


def test_baseline_detects_external_same_size_snapshot_rewrite(app):
    from domain import models

    cfg(app, people=[])
    rel = "database/热榜/2026-06-09/001.json"
    original = snapshot_rules.build_snapshot_payload("douyin_hot", "hot", "抖音热榜", [support.golden_item("x", "douyin_hot", "2026-06-09", 10)], "2026-06-09T08:00:00+08:00")
    app.repo.write_snapshot_rel(rel, original)
    code, web, _ = support.run_cli(app, "web-read", "--json")
    assert code == 0
    run_id = web["run"]
    old_size = app.repo.snapshot_abs(rel).stat().st_size
    rewritten = snapshot_rules.build_snapshot_payload(
        "douyin_hot", "hot", "抖音热榜",
        [models.Item(id="y", source="douyin_hot", title="标题 y", summary="摘要 y", url="https://example.com/y", published_at=support.at_local("2026-06-09", 10))],
        "2026-06-09T08:00:00+08:00",
    )
    external_repo = JsonRepository(app.base)
    external_repo.write_snapshot_rel(rel, rewritten)
    assert app.repo.snapshot_abs(rel).stat().st_size == old_size
    code, payload, _ = support.run_cli(app, "diff", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_RUN_STALE"


def test_web_read_stdout_skips_store_baseline(app, monkeypatch):
    cfg(app, people=support.DEFAULT_PEOPLE)
    app.http_factory = lambda: support.standard_http()

    def boom():
        raise AssertionError("web-read --stdout 不应计算 store_baseline")

    monkeypatch.setattr(app.repo, "store_baseline", boom)
    code, _, out = support.run_cli(app, "web-read", "--stdout")
    assert code == 0 and json.loads(out)["stats"]["ok"] == 3


def test_run_expired_after_ttl(app, clock):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, web, _ = support.run_cli(app, "web-read", "--json")
    run_id = web["run"]
    clock.advance(1801)
    code, payload, _ = support.run_cli(app, "diff", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_RUN_EXPIRED"
    code, payload, _ = support.run_cli(app, "grab", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_RUN_EXPIRED"
    code, payload, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_RUN_EXPIRED"


def test_busy_lock_returns_e_busy(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    app.lock = lambda timeout=0.15: app.lock_factory.lock(timeout=timeout)
    holder = app.lock_factory.lock(timeout=0.1).acquire()
    try:
        code, payload, _ = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "11", "--json")
        assert code == 2 and payload["code"] == "E_BUSY"
        code, payload, _ = support.run_cli(app, "run", "--json")
        assert code == 2 and payload["code"] == "E_BUSY"
    finally:
        holder.release()
    code, payload, _ = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "11", "--json")
    assert code == 0 and payload["value"] == 11


def test_update_resumes_from_interrupted_journal(app, clock, monkeypatch):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, web, _ = support.run_cli(app, "web-read", "--json")
    run_id = web["run"]
    support.run_cli(app, "diff", "--run", run_id, "--json")
    support.run_cli(app, "grab", "--run", run_id, "--json")

    real_write = app.repo.write_snapshot_bytes

    def flaky(rel, payload):
        raise DatabaseError("模拟提交中断")

    monkeypatch.setattr(app.repo, "write_snapshot_bytes", flaky)
    code, payload, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_DB"
    saved = app.staging.read_commit(run_id)
    assert saved["phase"] == "applying" and "模拟提交中断" in saved["error"]
    assert saved["applied"]["media"]  # 媒体已先落盘
    assert app.repo.scan_snapshots() == []
    monkeypatch.setattr(app.repo, "write_snapshot_bytes", real_write)

    code, resumed, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 0 and resumed["phase"] == "committed" and resumed["resumed_from"] == "applying"
    assert isinstance(resumed["state"], dict) and resumed["state"]["written"] is True
    assert resumed["snapshots_written"] == 3
    assert len(app.repo.scan_snapshots()) == 3
    assert app.repo.load_state_checked()["people_cursor"] == 0
    code, again, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 0 and again["already_committed"] is True and "resumed_from" not in again
    assert again["state"] == resumed["state"]
    code, page, _ = support.run_cli(app, "render", "--run", run_id, "--json")
    assert code == 0 and page["items"] >= 8

    # 恢复后若配置又变化，未完成的 prepared journal 也不能继续提交
    clock.advance(60)
    code, web2, _ = support.run_cli(app, "web-read", "--json")
    run2 = web2["run"]
    support.run_cli(app, "diff", "--run", run2, "--json")
    support.run_cli(app, "grab", "--run", run2, "--json")
    monkeypatch.setattr(app.repo, "write_snapshot_bytes", flaky)
    code, payload, _ = support.run_cli(app, "update", "--run", run2, "--json")
    assert code == 2 and payload["code"] == "E_DB"
    monkeypatch.setattr(app.repo, "write_snapshot_bytes", real_write)
    # 截断为 prepared 阶段模拟进程在写任何数据前就崩溃
    journal = app.staging.read_commit(run2)
    journal["phase"] = "prepared"
    journal["applied"] = {"media": [], "snapshots": [], "state": False, "prune": None}
    journal["error"] = ""
    app.staging.write_commit(run2, journal)
    code, _, _ = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "9", "--json")
    code, payload, _ = support.run_cli(app, "update", "--run", run2, "--json")
    assert code == 2 and payload["code"] == "E_RUN_STALE"


def test_update_and_grab_precondition_errors(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, payload, _ = support.run_cli(app, "update", "--run", "20260610-080000-abcdef01", "--json")
    assert code == 2 and payload["code"] == "E_RUN_EXPIRED"
    code, payload, _ = support.run_cli(app, "diff", "--run", "../evil", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, web, _ = support.run_cli(app, "web-read", "--json")
    run_id = web["run"]
    code, payload, _ = support.run_cli(app, "grab", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_USAGE" and "diff" in payload["error"]
    code, payload, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_USAGE" and "diff" in payload["error"]
    support.run_cli(app, "diff", "--run", run_id, "--json")
    code, payload, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_USAGE" and "grab" in payload["error"]
    code, payload, _ = support.run_cli(app, "grab", "--run", run_id, "--subject", "不存在", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "grab", "--run", run_id, "--limit", "-1", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, grab, _ = support.run_cli(app, "grab", "--run", run_id, "--limit", "0", "--json")
    assert code == 0 and grab["stats"]["downloaded"] == 0 and grab["stats"]["skipped"] == 3
    code, update, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 0 and update["phase"] == "committed"


def test_new_root_force_requires_explicit_environment(app, monkeypatch):
    monkeypatch.delenv("DAILYBRIEF_ALLOW_FORCE", raising=False)
    code, payload, _ = support.run_cli(app, "web-read", "--dry-run", "--force", "--json")
    assert code == 2 and payload["code"] == "E_GATE" and "DAILYBRIEF_ALLOW_FORCE" in payload["error"]
    monkeypatch.setenv("DAILYBRIEF_ALLOW_FORCE", "1")
    code, payload, _ = support.run_cli(app, "web-read", "--dry-run", "--force", "--json")
    assert code == 0 and payload["dry_run"] is True
    assert not app.repo.config_exists() and not app.staging.list_runs()
    assert not (app.repo.base / ".dailybrief.lock").exists()
    app.http_factory = lambda: support.standard_http()
    code, payload, _ = support.run_cli(app, "web-read", "--stdout", "--force", "--json")
    assert code == 0 and payload["stats"]["ok"] == 1
    assert not app.repo.config_exists() and not app.staging.list_runs()
    assert not (app.repo.base / ".dailybrief.lock").exists()
def test_internal_traceback_only_with_debug(app, monkeypatch):
    cfg(app)

    def broken():
        raise RuntimeError("boom-secret")

    monkeypatch.setattr(app.repo, "load", broken)
    code, payload, out = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "11", "--json")
    assert code == 2 and payload["code"] == "E_INTERNAL" and "Traceback" not in out
    code, payload, out = support.run_cli(app, "settings", "set", "--key", "热榜条数", "--value", "11", "--json", "--debug")
    assert code == 2 and '"code": "E_INTERNAL"' in out and "Traceback" in out  # stderr 调试栈与 stdout JSON 分属两路


def test_network_and_images_run_outside_global_lock(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    active = {"locks": 0}
    violations = []

    @contextlib.contextmanager
    def tracked_lock(timeout=0.15):
        active["locks"] += 1
        try:
            yield
        finally:
            active["locks"] -= 1

    class CheckingHttp(support.FakeHttp):
        def get(self, url, **kwargs):
            if active["locks"]:
                violations.append(url)
            return super().get(url, **kwargs)

    routes = support.standard_http().routes
    checking = CheckingHttp(routes=routes)
    app.lock = tracked_lock
    app.http_factory = lambda: checking
    code, payload, out = support.run_cli(app, "run", "--json")
    assert code == 0, out
    assert violations == []


# ---------------- render 选项与错误 ----------------

def test_render_options_and_errors(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, payload, _ = support.run_cli(app, "render", "--latest", "--json")
    assert code == 2 and payload["code"] == "E_USAGE" and "还没有任何日报页" in payload["error"]
    code, payload, _ = support.run_cli(app, "render", "--date", "2026-02-30", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "render", "--run", "20260610-080000-abcdef01", "--json")
    assert code == 2 and payload["code"] == "E_RUN_EXPIRED"
    code, payload, _ = support.run_cli(app, "render", "--latest", "--date", "2026-06-10", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "render", "--target", "search", "--date", "2026-06-10", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, payload, _ = support.run_cli(app, "render", "--run", "../evil", "--json")
    assert code == 2 and payload["code"] == "E_USAGE"
    code, web, _ = support.run_cli(app, "web-read", "--json")
    run_id = web["run"]
    code, payload, _ = support.run_cli(app, "render", "--run", run_id, "--json")
    assert code == 2 and payload["code"] == "E_USAGE" and "尚未提交完成" in payload["error"]
    code, payload, _ = support.run_cli(app, "render", "--date", "2026-06-10", "--json")
    assert code == 0 and payload["name"] == "2026-06-10-第1期.html" and payload["empty"] is True
    code, payload, _ = support.run_cli(app, "render", "--target", "search", "--json")
    assert code == 0 and payload["name"] == "全库搜索.html"
    code, payload, _ = support.run_cli(app, "render", "--latest", "--json")
    assert code == 0 and payload["name"] == "2026-06-10-第2期.html"


# ---------------- cleanup / check ----------------

def test_cleanup_preview_apply_retention_and_results(app, clock):
    cfg(app, people=support.DEFAULT_PEOPLE)
    used = "a" * 40 + ".jpg"
    orphan = "b" * 40 + ".jpg"
    for date in ("2026-05-01", "2026-05-10", "2026-05-12", "2026-06-10"):
        item = support.golden_item("h-" + date, "douyin_hot", date, 10)
        if date == "2026-06-10":
            item.cover_file = used
        snap = snapshot_rules.build_snapshot_payload("douyin_hot", "hot", "抖音热榜", [item], date + "T08:00:00+08:00")
        app.repo.write_snapshot_rel("database/热榜/%s/001.json" % date, snap)
    app.repo.write_media(used, support.PNG_BYTES)
    app.repo.write_media(orphan, support.PNG_BYTES)
    app.repo.write_url_cache({"https://example.com/a.png": used, "https://example.com/orphan.png": orphan})
    for name in ("2026-05-01-第1期.html", "2026-06-08-第1期.html", "2026-06-10-第1期.html", "全库搜索.html"):
        app.repo.publish_result(name, b"<html>" + name.encode())

    code, preview, out = support.run_cli(app, "cleanup", "--result-days", "3", "--json")
    assert code == 0 and preview["dry_run"] is True and preview["keep_from"] == "2026-05-12"
    assert preview["prune"]["removed"] == ["database/热榜/2026-05-01", "database/热榜/2026-05-10"]
    assert preview["prune"]["covers"] == [orphan]
    assert preview["results"]["removed"] == ["2026-05-01-第1期.html"]
    assert app.repo.snapshot_abs("database/热榜/2026-05-01/001.json").exists()  # 预演不删
    assert app.repo.read_cover(orphan) is not None

    code, applied, out = support.run_cli(app, "cleanup", "--apply", "--result-days", "3", "--json")
    assert code == 0 and applied["dry_run"] is False
    assert applied["prune"]["removed"] == ["database/热榜/2026-05-01", "database/热榜/2026-05-10"]
    assert applied["prune"]["covers"] == [orphan]
    assert applied["results"]["removed"] == ["2026-05-01-第1期.html"]
    assert applied["search"]["ok"] is True
    assert not app.repo.snapshot_abs("database/热榜/2026-05-01/001.json").exists()
    assert app.repo.snapshot_abs("database/热榜/2026-05-12/001.json").exists()
    assert app.repo.snapshot_abs("database/热榜/2026-06-10/001.json").exists()
    assert app.repo.read_cover(orphan) is None and app.repo.read_cover(used) is not None
    assert app.repo.read_result("2026-05-01-第1期.html") is None
    assert app.repo.read_result("2026-06-08-第1期.html") is not None
    assert app.repo.read_result("全库搜索.html") is not None
    code, out2, out = support.run_cli(app, "cleanup", "--apply", "--result-days", "3")
    assert code == 0 and "已清理" in out
    code, bad, _ = support.run_cli(app, "cleanup", "--result-days", "0", "--json")
    assert code == 2 and bad["code"] == "E_USAGE"


def test_cleanup_removes_expired_staging_runs(app, clock):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, web, _ = support.run_cli(app, "web-read", "--json")
    run_id = web["run"]
    clock.advance(1900)
    code, preview, _ = support.run_cli(app, "cleanup", "--json")
    assert run_id in preview["staging"]["removed"] and app.staging.exists(run_id)
    code, applied, _ = support.run_cli(app, "cleanup", "--apply", "--json")
    assert run_id in applied["staging"]["removed"] and not app.staging.exists(run_id)


def test_hot_reference_is_shared_when_today_snapshot_is_corrupt(skill_copy, clock):
    """P1 回归：diff 回退昨日时，update 不得改用损坏当日快照的空对象。"""
    from domain import models
    from domain.identity import content_fingerprint

    http = support.FakeHttp()
    http.add(douyin.HOT_URL, {
        "status_code": 0,
        "word_list": [{"word": "同一热点", "hot_value": 100, "sentence_id": "hot-stable"}],
        "active_time": support.beijing_now_text(),
    })
    local_app = support.make_app(skill_copy, clock=clock, http=http)
    cfg(local_app, people=[])
    items = douyin.parse({"word_list": [{"word": "同一热点", "hot_value": 100, "sentence_id": "hot-stable"}]})
    first_seen = "2026-06-09T08:00:00+08:00"
    items[0].published_at = first_seen
    payload = snapshot_rules.build_snapshot_payload("douyin_hot", "hot", "抖音热榜", items, first_seen)
    yesterday_rel = "database/热榜/2026-06-09/001.json"
    today_rel = "database/热榜/2026-06-10/001.json"
    local_app.repo.write_snapshot_rel(yesterday_rel, payload)
    local_app.repo.write_snapshot_rel(today_rel, payload)
    target = local_app.repo.snapshot_abs(today_rel)
    target.write_bytes(target.read_bytes() + b"\x00CORRUPT")

    code, web, _ = support.run_cli(local_app, "web-read", "--json")
    assert code == 0 and web["stats"]["ok"] == 1
    run_id = web["run"]
    assert support.run_cli(local_app, "diff", "--run", run_id, "--json")[0] == 0
    assert support.run_cli(local_app, "grab", "--run", run_id, "--json")[0] == 0
    code, updated, _ = support.run_cli(local_app, "update", "--run", run_id, "--json")
    assert code == 0 and updated["phase"] == "committed"
    journal = local_app.staging.read_commit(run_id)
    sha = journal["planned_snapshots"][0]["sha256"]
    stored = json.loads(local_app.staging.read_staged_snapshot(run_id, sha))
    actual = content_fingerprint([models.Item.from_dict(row) for row in stored["items"]])
    assert stored["items"][0]["published_at"] == first_seen
    assert stored["fingerprint"] == actual == local_app.staging.read_diff(run_id)["hot"]["fingerprint"]


def test_update_rejects_rearmed_gate_before_writing(app):
    cfg(app, people=[])
    code, web, _ = support.run_cli(app, "web-read", "--json")
    assert code == 0
    run_id = web["run"]
    assert support.run_cli(app, "diff", "--run", run_id, "--json")[0] == 0
    assert support.run_cli(app, "grab", "--run", run_id, "--json")[0] == 0
    assert support.run_cli(app, "menu", "--mark-only", "--json")[0] == 0
    code, result, _ = support.run_cli(app, "update", "--run", run_id, "--json")
    assert code == 2 and result["code"] == "E_RUN_STALE"
    assert app.repo.scan_snapshots() == []


def test_check_command_detects_problems_and_probe_write(app):
    cfg(app, people=support.DEFAULT_PEOPLE)
    code, result, out = support.run_cli(app, "check", "--json")
    assert code == 0 and result["ok"] is True
    # 默认 check 只读：不创建 database/ 或 result/
    assert not (app.base / "database").exists() and not (app.base / "result").exists()
    checks = {row["name"]: row for row in result["checks"]}
    for name in ("python", "config", "write", "database", "snapshots", "state", "schemas", "templates", "menu", "dependencies", "settings"):
        assert checks[name]["ok"] is True, (name, checks[name])
    # manifest 可能尚未生成（开发期）；一旦存在就必须通过
    manifest = app.base / "manifest.json"
    if not manifest.exists():
        assert checks["manifest"]["ok"] is False
    code, result2, out = support.run_cli(app, "check", "--probe-write", "--json")
    assert code == 0 and result2["ok"] is True
    checks2 = {row["name"]: row for row in result2["checks"]}
    assert checks2["write"]["ok"] is True and "试写" in checks2["write"]["detail"]
    assert not (paths.database_dir(app.base) / ".write-probe").exists()
    code, text_out, out = support.run_cli(app, "check")
    assert code == 0 and "[OK  ] python" in out and "结论：" in out

    (app.base / "config.json").write_text("{bad json", encoding="utf-8")
    code, broken, _ = support.run_cli(app, "check", "--json")
    broke = {row["name"]: row for row in broken["checks"]}
    assert code == 2 and broken["ok"] is False and broke["config"]["ok"] is False and broke["config"].get("fix")
    template = app.base / "assets" / "template" / "ui.js"
    template.unlink()
    code, broken2, _ = support.run_cli(app, "check", "--json")
    broke2 = {row["name"]: row for row in broken2["checks"]}
    assert code == 2 and broke2["templates"]["ok"] is False and "ui.js" in broke2["templates"]["detail"]


def test_check_manifest_roundtrip(app):
    """生成本地 manifest 后 check 的 manifest 项必须通过；篡改文件则不通过。"""
    sys.path.insert(0, str(support.ROOT / "tools"))
    import build_manifest

    cfg(app, people=support.DEFAULT_PEOPLE)
    manifest = build_manifest.build_manifest(app.base)
    assert manifest["version"] == "8.0.0" and len(manifest["files"]) >= 15
    code, result, _ = support.run_cli(app, "check", "--json")
    checks = {row["name"]: row for row in result["checks"]}
    assert checks["manifest"]["ok"] is True
    assert checks["versions"]["ok"] is True
    (app.base / "LICENSE").write_text("tampered", encoding="utf-8")
    code, changed, _ = support.run_cli(app, "check", "--json")
    checks2 = {row["name"]: row for row in changed["checks"]}
    assert checks2["manifest"]["ok"] is False and "哈希不符" in checks2["manifest"]["detail"]