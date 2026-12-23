"""测试辅助：FakeHttp、CLI 运行器、Fake App 装配、golden 数据布置。"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
FIX = TESTS_DIR / "fixtures" / "v701"

import cli  # noqa: E402
from adapters import images_pillow  # noqa: E402
from adapters.json_repository import JsonRepository  # noqa: E402
from adapters.lock_filelock import LockFactory  # noqa: E402
from adapters.sources import douyin  # noqa: E402
from adapters.staging_store import StagingStore  # noqa: E402
from bootstrap import AppContext, SourceModules  # noqa: E402
from ports.clock import FakeClock  # noqa: E402
from ports.http import HttpError, HttpResponse  # noqa: E402


def _png(size=(640, 360), color=(200, 80, 60)) -> bytes:
    try:
        from PIL import Image
    except Exception:  # pragma: no cover
        return b""
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


PNG_BYTES = _png()


class FakeHttp:
    """按 URL 前缀/精确匹配返回预设响应的 HttpClient 替身。"""

    def __init__(self, routes: Optional[Dict[str, Any]] = None):
        self.routes: Dict[str, Any] = dict(routes or {})
        self.calls: List[str] = []
        self.closed = False

    def add(self, url: str, body: Any, status: int = 200, headers: Optional[Dict[str, str]] = None, content_type: str = "application/json") -> None:
        if isinstance(body, bytes):
            data = body
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.routes[url] = (status, {"content-type": content_type, **(headers or {})}, data)

    def fail(self, url: str, exc: Exception) -> None:
        self.routes[url] = exc

    def get(self, url, headers=None, timeout=12.0, max_bytes=1024 * 1024, deadline=None):
        self.calls.append(url)
        hit = None
        for key in sorted(self.routes, key=len, reverse=True):
            if url == key or url.startswith(key):
                hit = self.routes[key]
                break
        if hit is None:
            raise HttpError("no route: %s" % url)
        if isinstance(hit, Exception):
            raise hit
        status, resp_headers, data = hit
        if status >= 400:
            from ports.http import HttpStatusError

            raise HttpStatusError(status, url, resp_headers)
        return HttpResponse(status=status, url=url, headers=dict(resp_headers), body=data)

    def close(self):
        self.closed = True


def beijing_now_text() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def standard_http() -> FakeHttp:
    """默认四条路线：热榜、B站搜索、B站头像、RSS、图片。使用 v7 fixtures。"""
    http = FakeHttp()
    hot = json.loads((FIX / "douyin_hot.ok.json").read_text(encoding="utf-8"))
    # v7 原始夹具保持不变；仅测试响应装配层补真实接口现有的动态新鲜度字段。
    hot["active_time"] = beijing_now_text()
    http.add(douyin.HOT_URL, hot)
    http.add("https://api.bilibili.com/x/space/arc/search", (FIX / "bilibili.ok.json").read_bytes())
    http.add("https://api.bilibili.com/x/space/acc/info", b'{"code":0,"data":{"face":""}}')
    http.add("https://example.com/feed.xml", (FIX / "rss.ok.xml").read_bytes(), content_type="application/rss+xml")
    http.add("https://i0.hdslb.com/", PNG_BYTES, content_type="image/png")
    http.add("https://example.com/img/", PNG_BYTES, content_type="image/png")
    return http


def make_app(root: Path, *, clock: Any = None, http: Any = None) -> AppContext:
    clock = clock or FakeClock()
    if http is None:
        http = standard_http()

    def factory():
        return http

    from adapters import atomic_fs, commit_journal
    from adapters.sources import bilibili, douyin, rss

    return AppContext(
        base=Path(root),
        repo=JsonRepository(root),
        staging=StagingStore(root),
        clock=clock,
        lock_factory=LockFactory(root),
        http_factory=factory,
        media=images_pillow,
        sources=SourceModules(bilibili, douyin, rss),
        journal=commit_journal,
        atomic=atomic_fs,
    )


def run_cli(app: Any, *args: str):
    """进程内调用 cli.main，返回 (exit_code, json_payload_or_None, raw_output)。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = cli.main([str(a) for a in args], app=app)
    out = buf.getvalue()
    payload = None
    text = out.strip()
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except ValueError:
            payload = None
    return code, payload, out


def seed_config(repo: Any, *, onboarded: bool = True, people: Optional[List[Dict[str, Any]]] = None, zones: Optional[List[Dict[str, Any]]] = None, settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from domain import config_rules

    config = config_rules.default_config()
    if onboarded:
        config["onboarding"].update({"seen_at": "2026-06-01T08:00:00+08:00", "choice": 1, "chosen_at": "2026-06-01T08:00:05+08:00", "awaiting_choice": False, "awaiting_since": ""})
    if people is not None:
        config["people"] = people
    if zones is not None:
        config["zones"] = zones
    if settings:
        config["settings"].update(settings)
    repo.save(config)
    return config


DEFAULT_PEOPLE = [
    {"platform": "bilibili", "name": "UP甲", "uid": "112200", "enabled": True},
    {"platform": "rss", "name": "订阅", "url": "https://example.com/feed.xml", "enabled": True},
]


# ---------------- golden 布置 ----------------

def at_local(date_str: str, hour: int = 12) -> str:
    return datetime.strptime(date_str, "%Y-%m-%d").replace(hour=hour, minute=0, second=0, microsecond=0).astimezone().isoformat()


def golden_item(id_: str, source: str, date_str: str, hour: int, owner: str = ""):
    from domain import models

    return models.Item(
        id=id_, source=source, title="标题 %s" % id_, summary="摘要 %s" % id_,
        url="https://example.com/%s" % id_, owner_id=owner, author="",
        published_at=at_local(date_str, hour), cover_file="",
    )


def seed_golden_repo(repo: Any) -> None:
    """按 v7 golden 夹具布置 2026-06-09/10 的快照与 config，供 golden 对比。"""
    from domain import config_rules, snapshot_rules
    from domain.diff_rules import snapshot_rel_path

    def seed(source, key, name, items, fetched):
        payload = snapshot_rules.build_snapshot_payload(source, key, name, items, fetched)
        repo.write_snapshot_rel(snapshot_rel_path(source, key, fetched[:10], "001.json"), payload)

    rss_id = "rss:example-com-" + hashlib.sha1(b"https://example.com/feed").hexdigest()[:8]
    seed("bilibili", "bilibili:1000001", "示例UP主", [golden_item("a-0", "bilibili", "2026-06-09", 12), golden_item("a-1", "bilibili", "2026-06-09", 13)], at_local("2026-06-09", 8))
    seed("rss", rss_id, "示例订阅", [golden_item("r-0", "rss", "2026-06-09", 10, owner=rss_id)], at_local("2026-06-09", 8))
    seed("bilibili", "bilibili:1000001", "示例UP主", [golden_item("a-0", "bilibili", "2026-06-09", 12), golden_item("a-1", "bilibili", "2026-06-09", 13), golden_item("c-0", "bilibili", "2026-06-10", 14)], at_local("2026-06-10", 8))
    seed("bilibili", "bilibili:1000002", "生活博主", [golden_item("b-0", "bilibili", "2026-06-10", 9, owner="1000002"), golden_item("b-1", "bilibili", "2026-06-10", 11, owner="1000002")], at_local("2026-06-10", 8))
    seed("rss", rss_id, "示例订阅", [golden_item("r-0", "rss", "2026-06-09", 10, owner=rss_id), golden_item("r-1", "rss", "2026-06-10", 16, owner=rss_id)], at_local("2026-06-10", 8))
    seed("douyin_hot", "hot", "抖音热榜", [golden_item("h-0", "douyin_hot", "2026-06-10", 10), golden_item("h-1", "douyin_hot", "2026-06-10", 10), golden_item("h-2", "douyin_hot", "2026-06-10", 10)], at_local("2026-06-10", 9))
    cfg = config_rules.default_config()
    cfg["people"] = [
        {"platform": "bilibili", "name": "示例UP主", "uid": "1000001", "enabled": True},
        {"platform": "bilibili", "name": "生活博主", "uid": "1000002", "enabled": True},
        {"platform": "rss", "name": "示例订阅", "url": "https://example.com/feed", "enabled": True},
    ]
    cfg["zones"] = [
        {"name": "科技", "members": ["bilibili:1000001", "bilibili:1000002"]},
        {"name": "生活", "members": ["bilibili:1000002"]},
    ]
    repo.save(cfg)


def load_vec(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


DATA_RE = re.compile(r'<script id="dailybrief-data" type="application/json">(.*?)</script>', re.S)


def html_digests(page_file: str, version: str):
    raw = Path(page_file).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    html = raw.decode("utf-8-sig")
    match = DATA_RE.search(html)
    assert match
    digest = hashlib.sha256(html.replace(version, "<VERSION>").encode("utf-8")).hexdigest()
    data_digest = hashlib.sha256(match.group(1).encode("utf-8")).hexdigest()
    return digest, data_digest, html