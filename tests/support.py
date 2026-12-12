"""Test helpers: fixtures whose dates are relative to now (no time bombs)."""
from __future__ import annotations

import email.utils
import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _stamp(days_ago: float) -> datetime:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).replace(microsecond=0)


def _shift_rss(text: str) -> str:
    counter = {"index": 0}

    def replace(match: re.Match) -> str:
        value = email.utils.format_datetime(_stamp(1 + counter["index"] * 0.5))
        counter["index"] += 1
        return "<pubDate>%s</pubDate>" % value

    return re.sub(r"<pubDate>[^<]+</pubDate>", replace, text)


def make_fixtures(target: Path) -> Path:
    """Copy fixtures to target, rewriting every timestamp to "recent"."""
    target.mkdir(parents=True, exist_ok=True)
    for name in ("bilibili.fail.json", "douyin_hot.fail.json", "rss.fail.xml"):
        source = FIXTURES / name
        if source.exists():
            shutil.copy2(source, target / name)

    bilibili = json.loads((FIXTURES / "bilibili.ok.json").read_text(encoding="utf-8"))
    for index, item in enumerate(bilibili.get("items") or []):
        item["pubdate"] = _stamp(1 + index * 0.25).isoformat()
    (target / "bilibili.ok.json").write_text(json.dumps(bilibili, ensure_ascii=False), encoding="utf-8")

    douyin = json.loads((FIXTURES / "douyin_hot.ok.json").read_text(encoding="utf-8"))
    (target / "douyin_hot.ok.json").write_text(json.dumps(douyin, ensure_ascii=False), encoding="utf-8")

    rss = (FIXTURES / "rss.ok.xml").read_text(encoding="utf-8")
    (target / "rss.ok.xml").write_text(_shift_rss(rss), encoding="utf-8")
    return target


def run_cli(args):
    """Run cli.main capturing stdout/stderr; shared by all CLI-level tests."""
    import io
    from contextlib import redirect_stderr, redirect_stdout

    import cli

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue()
