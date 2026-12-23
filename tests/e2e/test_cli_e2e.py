"""端到端测试：真实子进程运行 scripts/cli.py，覆盖 14 个顶层命令、结构化错误与并发锁。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).resolve().parent / "fake_run_driver.py"

TOP_COMMANDS = (
    "menu",
    "people",
    "zones",
    "settings",
    "inspect",
    "web-read",
    "diff",
    "grab",
    "update",
    "render",
    "search",
    "cleanup",
    "check",
    "run",
)


def _env(**extra: str) -> dict:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("DAILYBRIEF_DEBUG", None)
    env.pop("DAILYBRIEF_ALLOW_FORCE", None)
    env.update(extra)
    return env


def run_cli(skill: Path, *args: str, env_extra: dict | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(skill / "scripts" / "cli.py"), *args],
        cwd=str(skill),
        env=_env(**(env_extra or {})),
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def parse_json(proc: subprocess.CompletedProcess) -> dict:
    text = proc.stdout.strip()
    assert text.startswith("{"), "stdout 不是 JSON：%r / stderr=%r" % (proc.stdout[:200], proc.stderr[:200])
    return json.loads(text)


def test_version_help_and_no_args(skill_copy):
    proc = run_cli(skill_copy, "--version")
    assert proc.returncode == 0 and "dailybrief 8.0.0" in proc.stdout
    help_proc = run_cli(skill_copy, "--help")
    assert help_proc.returncode == 0
    for name in TOP_COMMANDS:
        assert name in help_proc.stdout, name
    for old in ("entry", "fetch", "build"):
        assert ("\n  %s " % old) not in help_proc.stdout
    bare = run_cli(skill_copy)
    assert bare.returncode == 0 and "Usage" in bare.stdout
    proc_js = run_cli(skill_copy, "--json", "--help")
    assert proc_js.returncode == 0 and "Usage" in proc_js.stdout


def test_legacy_commands_are_gone(skill_copy):
    for old in ("entry", "fetch", "build"):
        proc = run_cli(skill_copy, old, "--json")
        assert proc.returncode == 2
        payload = parse_json(proc)
        assert payload["ok"] is False and payload["code"] == "E_USAGE"


@pytest.mark.parametrize(
    "args",
    [
        ("bogus", "--json"),
        ("--json", "bogus"),
        ("inspect", "--json"),
        ("inspect", "--what", "list", "--days", "abc", "--json"),
        ("inspect", "--what", "nope", "--json"),
        ("render", "--date", "2026-02-30", "--json"),
        ("render", "--date", "2026-6-1", "--json"),
        ("grab", "--run", "../evil", "--json"),
        ("diff", "--run", "not-a-run-id", "--json"),
        ("web-read", "--json", "--unknown-flag"),
        ("menu", "--choose", "not-a-number", "--json"),
    ],
)
def test_structured_errors_for_bad_arguments(skill_copy, args):
    proc = run_cli(skill_copy, *args)
    assert proc.returncode == 2, (args, proc.stdout, proc.stderr)
    payload = parse_json(proc)
    assert payload["ok"] is False and payload["code"].startswith("E_")
    assert payload["error"]


def test_json_flag_anywhere_and_stdout_discipline(skill_copy):
    p1 = run_cli(skill_copy, "inspect", "--what", "status", "--json")
    p2 = run_cli(skill_copy, "--json", "inspect", "--what", "status")
    assert p1.returncode == 0 and p2.returncode == 0
    assert parse_json(p1)["snapshots"] == 0 and parse_json(p2)["snapshots"] == 0
    empty = run_cli(skill_copy, "inspect", "--what", "status", "--json")
    assert empty.stderr == ""
    text = run_cli(skill_copy, "inspect", "--what", "status")
    assert text.returncode == 0 and text.stdout.strip() and not text.stdout.strip().startswith("{")


def test_gate_and_config_commands_via_subprocess(skill_copy):
    blocked = run_cli(skill_copy, "web-read", "--dry-run", "--json")
    assert blocked.returncode == 2
    payload = parse_json(blocked)
    assert payload["code"] == "E_GATE" and payload["must_stop"] is True
    # 门禁被拦时不产生 run，也不改配置
    assert not (skill_copy / "config.json").exists()

    menu = run_cli(skill_copy, "menu", "--json")
    assert menu.returncode == 0 and "1｜" in menu.stdout
    mark = run_cli(skill_copy, "menu", "--mark-only", "--json")
    assert mark.returncode == 0
    choose = run_cli(skill_copy, "menu", "--choose", "0", "--json")
    assert choose.returncode == 0 and parse_json(choose)["choice"] == 8 and parse_json(choose)["awaiting_choice"] is False
    dry = run_cli(skill_copy, "web-read", "--dry-run", "--json")
    assert dry.returncode == 0
    dry_payload = parse_json(dry)
    assert dry_payload["dry_run"] is True and [t["key"] for t in dry_payload["targets"]] == ["hot"]
    assert not (skill_copy / "database").exists()

    add = run_cli(skill_copy, "people", "add", "--platform", "rss", "--name", "示例订阅", "--url", "https://example.com/feed.xml", "--json")
    assert add.returncode == 0 and parse_json(add)["action"] == "added"
    zone = run_cli(skill_copy, "zones", "add", "阅读", "--member", "示例订阅", "--json")
    assert zone.returncode == 0 and parse_json(zone)["members"] == ["rss:example-com-6904f1c4"]
    setting = run_cli(skill_copy, "settings", "set", "--key", "热榜条数", "--value", "12", "--json")
    assert setting.returncode == 0 and parse_json(setting)["value"] == 12
    bad_setting = run_cli(skill_copy, "settings", "set", "--key", "热榜条数", "--value", "99", "--json")
    assert bad_setting.returncode == 2 and parse_json(bad_setting)["code"] == "E_CONFIG"
    people = run_cli(skill_copy, "inspect", "--what", "people", "--json")
    assert people.returncode == 0 and parse_json(people)["count"] == 1
    status = run_cli(skill_copy, "inspect", "--what", "status", "--json")
    assert status.returncode == 0 and parse_json(status)["people"] == 1
    schedule = run_cli(skill_copy, "inspect", "--what", "schedule", "--json")
    assert schedule.returncode == 0 and "scripts/cli.py run" in parse_json(schedule)["cron"]
    listing = run_cli(skill_copy, "inspect", "--what", "list", "--json")
    assert listing.returncode == 0 and parse_json(listing)["days"] == 0


def test_offline_command_matrix_via_subprocess(skill_copy):
    assert run_cli(skill_copy, "menu", "--choose", "1", "--json").returncode == 0
    # 过期/不存在的 run：diff / grab / update / render --run 都应结构化拒绝
    for cmd in (["diff", "--run", "20260610-080000-abcdef01"], ["grab", "--run", "20260610-080000-abcdef01"], ["update", "--run", "20260610-080000-abcdef01"], ["render", "--run", "20260610-080000-abcdef01"]):
        proc = run_cli(skill_copy, *cmd, "--json")
        assert proc.returncode == 2, cmd
        payload = parse_json(proc)
        assert payload["ok"] is False and payload["code"] in ("E_RUN_EXPIRED", "E_USAGE")
    latest = run_cli(skill_copy, "render", "--latest", "--json")
    assert latest.returncode == 2 and parse_json(latest)["code"] == "E_USAGE"
    page = run_cli(skill_copy, "render", "--date", "2026-06-10", "--json")
    assert page.returncode == 0
    page_payload = parse_json(page)
    assert page_payload["empty"] is True and page_payload["name"] == "2026-06-10-第1期.html"
    html_path = Path(page_payload["file"])
    assert html_path.is_file() and html_path.read_bytes().startswith(b"\xef\xbb\xbf")
    search = run_cli(skill_copy, "search", "--refresh", "--force", "--json")
    assert search.returncode == 0 and parse_json(search)["name"] == "全库搜索.html"
    render_search = run_cli(skill_copy, "render", "--target", "search", "--force", "--json")
    assert render_search.returncode == 0 and parse_json(render_search)["name"] == "全库搜索.html"
    cleanup = run_cli(skill_copy, "cleanup", "--json")
    assert cleanup.returncode == 0 and parse_json(cleanup)["dry_run"] is True
    check = run_cli(skill_copy, "check", "--json")
    assert check.returncode == 0
    check_payload = parse_json(check)
    assert isinstance(check_payload["checks"], list) and any(row["name"] == "python" for row in check_payload["checks"])


def test_lock_contention_across_processes(skill_copy, app):
    run_cli(skill_copy, "menu", "--choose", "1", "--json")
    holder = app.lock_factory.lock(timeout=0.2).acquire()
    try:
        proc = run_cli(skill_copy, "settings", "set", "--key", "热榜条数", "--value", "11", "--json")
    finally:
        holder.release()
    assert proc.returncode == 2
    payload = parse_json(proc)
    assert payload["ok"] is False and payload["code"] == "E_BUSY"
    after = run_cli(skill_copy, "settings", "set", "--key", "热榜条数", "--value", "11", "--json")
    assert after.returncode == 0 and parse_json(after)["value"] == 11


def test_run_end_to_end_in_subprocess_with_fake_http(skill_copy):
    proc = subprocess.run(
        [sys.executable, str(DRIVER), str(skill_copy), "run"],
        cwd=str(skill_copy),
        env=_env(),
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, proc.stderr[-1000:]
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True and payload["partial"] is False
    assert payload["render"]["name"] == "2026-06-10-第1期.html" and payload["render"]["items"] >= 8
    assert payload["update"]["phase"] == "committed" and payload["diff"]["new_items"] == 10
    page = Path(payload["render"]["file"])
    assert page.is_file() and page.read_bytes().startswith(b"\xef\xbb\xbf")
    assert (skill_copy / "result" / "2026-06-10-第1期.html").is_file()
    # 再跑一次 r 命令：同日第二期，NEW 归零
    proc2 = subprocess.run(
        [sys.executable, str(DRIVER), str(skill_copy), "run"],
        cwd=str(skill_copy),
        env=_env(),
        capture_output=True,
        text=True,
        timeout=90,
    )
    payload2 = json.loads(proc2.stdout)
    assert proc2.returncode == 0 and payload2["render"]["name"] == "2026-06-10-第2期.html"
    check = run_cli(skill_copy, "check", "--json")
    assert check.returncode == 0


def test_live_canary_requires_explicit_flag():
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "live_canary.py")], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 1 and "--allow-network" in proc.stderr
