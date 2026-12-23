"""单元测试：安全与基础设施适配器（SSRF、重试、订阅安全解析、来源解析、图片、path/time/errors）。"""
from __future__ import annotations

import io
import socket
import time
from datetime import datetime, timedelta, timezone

import pytest
import support
from adapters import feed_secure, http_urllib3, images_pillow, retry_tenacity, schema_jsonschema, ssrf_policy
from adapters.sources import bilibili, douyin, rss
from domain import errors
from domain.errors import ConfigError, DailyBriefError, FetchError, FetchAllError, GateError, IoError, MediaError, RunExpiredError, SsrfError, UsageError
from ports.http import HttpError, HttpResponse, HttpStatusError, PolicyError, TransientHttpError
from shared import constants as C
from shared import paths
from shared.time import TimeError, local_date_of, parse_iso_strict, safe_timestamp, shift_date


# ---------------- SSRF / 目标地址策略 ----------------

def test_parse_target_accepts_https_and_normalizes():
    target = ssrf_policy.parse_target("HTTPS://Example.COM:443/path?q=1#frag")
    assert target.scheme == "https" and target.host == "example.com" and target.port == 443
    assert target.url == "https://example.com/path?q=1"
    with pytest.raises(PolicyError):
        ssrf_policy.parse_target("https://example.com:80/a")
    ipv6 = ssrf_policy.parse_target("https://[2606:4700:4700::1111]/a")
    assert ipv6.host == "2606:4700:4700::1111"
    assert ipv6.url == "https://[2606:4700:4700::1111]/a"
    assert http_urllib3._host_header(ipv6) == "[2606:4700:4700::1111]"
    from urllib.parse import urljoin
    redirected = ssrf_policy.parse_target(urljoin(ipv6.url, "/b"))
    assert redirected.url == "https://[2606:4700:4700::1111]/b"
    idn = ssrf_policy.parse_target("https://例子.测试/路径")
    assert idn.host.startswith("xn--")
    assert ssrf_policy.origin_of("https://example.com/a") == ("example.com", 443)
    assert ssrf_policy.origin_of("http://example.com/a") == ("", 0)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://example.com/a",
        "ftp://example.com/a",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://user:pass@example.com/a",
        "https://example.com:8443/a",
        "https://example.com:22/a",
        "https://",
        "https://example.com/" + "a" * 2048,
        "https://example.com/a b",
        "https://example.com/a\nb",
        "//example.com/a",
    ],
)
def test_parse_target_rejects_unsafe(url):
    with pytest.raises(PolicyError) as err:
        ssrf_policy.parse_target(url)
    assert err.value.code == "E_SSRF"


@pytest.mark.parametrize(
    "ip,expected",
    [
        ("8.8.8.8", True),
        ("1.1.1.1", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("172.16.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("0.0.0.0", False),
        ("100.64.0.1", False),
        ("224.0.0.1", False),
        ("::1", False),
        ("fe80::1", False),
        ("fc00::1", False),
        ("::ffff:127.0.0.1", False),
        ("not-an-ip", False),
    ],
)
def test_is_public_ip(ip, expected):
    assert ssrf_policy.is_public_ip(ip) is expected


def _resolver(records):
    return lambda host, port: records


def test_resolve_and_pin_public_and_mixed():
    records = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)), (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.35", 443))]
    assert ssrf_policy.resolve_and_pin("example.com", 443, _resolver(records)) == ["93.184.216.34", "93.184.216.35"]
    mixed = records + [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
    with pytest.raises(PolicyError):
        ssrf_policy.resolve_and_pin("example.com", 443, _resolver(mixed))
    with pytest.raises(TransientHttpError):
        ssrf_policy.resolve_and_pin("example.com", 443, _resolver([]))
    with pytest.raises(PolicyError):
        ssrf_policy.resolve_and_pin("127.0.0.1", 443, _resolver([]))
    assert ssrf_policy.resolve_and_pin("8.8.8.8", 443) == ["8.8.8.8"]

    def boom(host, port):
        raise socket.gaierror("dns down")

    with pytest.raises(TransientHttpError):
        ssrf_policy.resolve_and_pin("example.com", 443, boom)


# ---------------- urllib3 Host / 重定向适配 ----------------

class _FakeWireResponse:
    def __init__(self, status=200, headers=None, body=b"{}"):
        self.status = status
        self.headers = headers or {}
        self._chunks = [body, b""]

    def read(self, *args, **kwargs):
        return self._chunks.pop(0)

    def release_conn(self):
        pass

    def close(self):
        pass


def test_pinned_http_sends_original_host_and_recomputes_on_redirect():
    calls = []

    class Pool:
        def __init__(self):
            self.responses = [
                _FakeWireResponse(302, {"Location": "https://other.test/final"}),
                _FakeWireResponse(200, {}, b'{"ok":true}'),
            ]

        def urlopen(self, method, path, **kwargs):
            calls.append({"method": method, "path": path, **kwargs})
            return self.responses.pop(0)

    pool = Pool()
    client = http_urllib3.Urllib3HttpClient(resolver=lambda host, port: ["93.184.216.34"])
    client._pool = lambda host, port, ip: pool
    response = client.get(
        "https://example.test/start",
        headers={"Authorization": "secret", "Cookie": "a=b", "X-API-Key": "secret", "X-Keep": "no", "Accept": "application/json"},
        deadline=time.monotonic() + 5,
    )
    assert response.body == b'{"ok":true}'
    assert [call["headers"]["Host"] for call in calls] == ["example.test", "other.test"]
    second = calls[1]["headers"]
    assert second["Host"] == "other.test" and second["Accept"] == "application/json"
    for name in ("Authorization", "Cookie", "X-API-Key", "X-Keep"):
        assert name not in second


def test_http_pool_creation_is_thread_safe_and_worker_sized():
    from concurrent.futures import ThreadPoolExecutor

    client = http_urllib3.Urllib3HttpClient()
    try:
        with ThreadPoolExecutor(max_workers=12) as pool:
            clients = list(pool.map(lambda _: client._pool("example.com", 443, "93.184.216.34"), range(40)))
        assert len({id(item) for item in clients}) == 1
        assert clients[0].pool.maxsize == max(C.MAX_WORKERS, C.COVER_WORKERS)
    finally:
        client.close()


# ---------------- 重试 ----------------

def test_retryable_classification():
    assert retry_tenacity.is_retryable(TransientHttpError("timeout")) is True
    for status in (429, 500, 502, 503, 504):
        assert retry_tenacity.is_retryable(HttpStatusError(status, "https://example.com")) is True
    for status in (400, 401, 403, 404, 408, 410, 425, 501):
        assert retry_tenacity.is_retryable(HttpStatusError(status, "https://example.com")) is False
    assert retry_tenacity.is_retryable(HttpError("plain")) is False
    assert retry_tenacity.is_retryable(ValueError("x")) is False


def test_retry_after_supports_http_date():
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    now = datetime(2026, 6, 10, 8, 0, tzinfo=timezone.utc)
    future = format_datetime(now + timedelta(seconds=7), usegmt=True)
    error = HttpStatusError(429, "https://example.com", headers={"Retry-After": future})
    assert error.retry_after(now=now) == pytest.approx(7.0)
    past = format_datetime(now - timedelta(seconds=7), usegmt=True)
    assert HttpStatusError(429, headers={"Retry-After": past}).retry_after(now=now) == 0
    assert HttpStatusError(429, headers={"Retry-After": "invalid"}).retry_after(now=now) is None


def test_retry_call_succeeds_after_transient_failures():
    sleeps = []
    attempts = {"n": 0}
    retried = []

    def func():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise HttpStatusError(503, "https://example.com")
        return "ok"

    result = retry_tenacity.retry_call(func, attempts=3, base=0.1, cap=1.0, sleep=sleeps.append, jitter=lambda: 1.0, on_retry=lambda n, exc, w: retried.append((n, w)))
    assert result == "ok" and attempts["n"] == 3
    assert len(sleeps) == 2 and sleeps[0] == pytest.approx(0.1) and sleeps[1] == pytest.approx(0.2)
    assert [n for n, _w in retried] == [1, 2]
    assert [w for _n, w in retried] == [pytest.approx(0.1), pytest.approx(0.2)]


def test_retry_call_does_not_retry_permanent_error():
    attempts = {"n": 0}

    def func():
        attempts["n"] += 1
        raise HttpStatusError(404, "https://example.com")

    with pytest.raises(HttpStatusError):
        retry_tenacity.retry_call(func, attempts=3, sleep=lambda s: None)
    assert attempts["n"] == 1


def test_retry_call_exhausts_attempts_and_honors_retry_after():
    sleeps = []
    attempts = {"n": 0}

    def func():
        attempts["n"] += 1
        raise HttpStatusError(429, "https://example.com", headers={"Retry-After": "5"})

    with pytest.raises(HttpStatusError):
        retry_tenacity.retry_call(func, attempts=3, base=0.1, cap=6.0, sleep=sleeps.append, jitter=lambda: 1.0)
    assert attempts["n"] == 3
    assert sleeps == [pytest.approx(5.0), pytest.approx(5.0)]


def test_retry_call_respects_deadline():
    attempts = {"n": 0}
    now = {"t": 0.0}

    def func():
        attempts["n"] += 1
        raise TransientHttpError("timeout")

    def mono():
        now["t"] += 1.0
        return now["t"]

    with pytest.raises(TransientHttpError):
        retry_tenacity.retry_call(func, attempts=5, base=0.1, deadline=2.5, mono=mono, sleep=lambda s: None)
    assert attempts["n"] <= 3


# ---------------- 订阅安全解析 ----------------

def test_feed_secure_parses_rss_atom_and_limits():
    rss_rows = feed_secure.parse_feed((support.FIX / "rss.ok.xml").read_bytes(), base_url="https://example.com/feed.xml")
    assert len(rss_rows["rows"]) == 3
    first = rss_rows["rows"][0]
    assert first["title"].startswith("订阅文章一")
    assert first["link"] == "https://example.com/blog/post-1"
    assert first["cover"] == "https://example.com/img/one.png"
    atom = feed_secure.parse_feed((support.FIX / "atom.ok.xml").read_bytes())
    assert len(atom["rows"]) == 2 and atom["rows"][0]["title"].startswith("Atom")
    many = feed_secure.parse_feed((support.FIX / "rss.too_many.xml").read_bytes())
    assert len(many["rows"]) == 100


def test_feed_secure_rejects_dtd_entity_bomb_and_oversize():
    with pytest.raises(feed_secure.FeedError):
        feed_secure.validate_feed((support.FIX / "rss.fail.xml").read_bytes())
    with pytest.raises(feed_secure.FeedError):
        feed_secure.validate_feed((support.FIX / "rss.deep.xml").read_bytes())
    bomb = b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]><rss><channel><item><title>&lol2;</title></item></channel></rss>'
    with pytest.raises(feed_secure.FeedError):
        feed_secure.validate_feed(bomb)
    with pytest.raises(feed_secure.FeedError):
        feed_secure.validate_feed(b"<rss>" + b"x" * (C.RSS_MAX_DOCUMENT_BYTES + 1))
    with pytest.raises(feed_secure.FeedError):
        feed_secure.parse_feed(b"not xml at all")
    with pytest.raises(feed_secure.FeedError):
        feed_secure.validate_feed(12345)


def test_feedparser_receives_normalized_safe_tree(monkeypatch):
    captured = []

    def fake_parse(data):
        captured.append(data)
        return {"entries": [], "feed": {}, "bozo": 0}

    monkeypatch.setattr(feed_secure.feedparser, "parse", fake_parse)
    feed_secure.parse_feed(b'<rss><!-- raw-marker --><channel><title>Safe</title></channel></rss>')
    assert len(captured) == 1 and captured[0].startswith(b"<?xml")
    assert b"raw-marker" not in captured[0] and b"Safe" in captured[0]


# ---------------- 来源适配器 ----------------

def test_bilibili_source_parsing(fixtures_dir):
    import json

    ok = json.loads((fixtures_dir / "bilibili.ok.json").read_text(encoding="utf-8"))
    assert bilibili.valid(ok) is True
    items = bilibili.parse(ok, "112200", "UP甲")
    assert len(items) == 3
    assert items[0].url.startswith("https://www.bilibili.com/video/")
    assert items[0].cover.endswith("@480w_270h_1e_1c.jpg")
    assert items[0].author == "示例UP主" and items[0].owner_id == "112200"
    fresh = bilibili.parse(ok, "9", "新名字")
    assert fresh[0].author == "示例UP主" and fresh[0].owner_id == "9"
    empty = json.loads((fixtures_dir / "bilibili.empty.json").read_text(encoding="utf-8"))
    assert bilibili.valid(empty) is True and bilibili.parse(empty, "1") == []
    fail = json.loads((fixtures_dir / "bilibili.fail.json").read_text(encoding="utf-8"))
    assert bilibili.valid(fail) is False
    assert bilibili.valid({}) is False
    assert bilibili.valid({"code": 0, "data": {"list": {"vlist": ["bad"]}}}) is False
    cover_thumb = bilibili.thumbnail_url("https://i0.hdslb.com/bfs/archive/a.jpg", "cover")
    avatar_thumb = bilibili.thumbnail_url("https://i0.hdslb.com/bfs/archive/a.jpg", "avatar")
    assert cover_thumb == "https://i0.hdslb.com/bfs/archive/a.jpg@480w_270h_1e_1c.jpg"
    assert bilibili.thumbnail_url("https://example.com/a.jpg", "cover") == "https://example.com/a.jpg"
    assert bilibili.fallback_urls(cover_thumb) == [cover_thumb, "https://i0.hdslb.com/bfs/archive/a.jpg"]
    assert bilibili.fallback_urls(avatar_thumb) == [avatar_thumb, "https://i0.hdslb.com/bfs/archive/a.jpg"]
    assert bilibili.fallback_urls("https://example.com/a.jpg") == ["https://example.com/a.jpg"]
    assert bilibili.fallback_urls("https://i0.hdslb.com/bfs/archive/a.jpg") == ["https://i0.hdslb.com/bfs/archive/a.jpg"]
    assert bilibili.fallback_urls("") == []
    assert bilibili.rows(ok) == ok["data"]["list"]["vlist"]
    for shape in ({}, {"data": {}}, {"data": {"result": [{"bvid": "x"}]}}, {"items": [{"bvid": "x"}]}, {"data": {"list": {"vlist": "bad"}}}):
        assert bilibili.rows(shape) == []
    assert bilibili.avatar_url({"data": {"result": [{"owner": {"face": "https://i0.hdslb.com/a.jpg"}}]}}) == ""
    assert bilibili.avatar_url(None) == ""
    assert bilibili.build_url("112200").endswith("mid=112200&pn=1&ps=10")
    assert "bilibili.com/space/112200" in bilibili.headers("112200")["Referer"]


def test_douyin_hot_source_parsing(fixtures_dir):
    import json

    ok = json.loads((fixtures_dir / "douyin_hot.ok.json").read_text(encoding="utf-8"))
    assert douyin.valid(ok) is True
    items = douyin.parse(ok)
    assert len(items) == 4 and items[0].title == "热榜第一词"
    assert items[0].url.startswith("https://www.douyin.com/search/")
    over = json.loads((fixtures_dir / "douyin_hot.over30.json").read_text(encoding="utf-8"))
    assert len(douyin.parse(over)) == 30
    assert douyin.valid(json.loads((fixtures_dir / "douyin_hot.fail.json").read_text(encoding="utf-8"))) is False
    assert douyin.valid(json.loads((fixtures_dir / "douyin_hot.bad_structure.json").read_text(encoding="utf-8"))) is False


def test_douyin_active_time_naive_is_beijing():
    expected = datetime(2026, 6, 10, 8, tzinfo=timezone(timedelta(hours=8))).timestamp()
    assert douyin._active_timestamp("2026-06-10 08:00:00") == expected
    assert douyin._active_timestamp("2026-06-10T08:00:00+08:00") == expected
    assert douyin._active_timestamp("2026-06-10T00:00:00Z") == expected


def test_douyin_fetch_rejects_missing_or_stale_active_time():
    http = support.FakeHttp()
    http.add(douyin.HOT_URL, {"status_code": 0, "word_list": []})
    with pytest.raises(HttpError, match="active_time"):
        douyin.fetch_hot(http, deadline=time.monotonic() + 5)
    stale = support.FakeHttp()
    stale.add(douyin.HOT_URL, {"status_code": 0, "active_time": "2000-01-01 00:00:00", "word_list": []})
    with pytest.raises(HttpError, match="陈旧"):
        douyin.fetch_hot(stale, deadline=time.monotonic() + 5)


def test_schema_dir_does_not_fallback_to_packaged_schemas(tmp_path):
    with pytest.raises(errors.SchemaError):
        schema_jsonschema.validator_for("config", base=tmp_path)


def test_inline_media_cache_key_includes_max_bytes():
    from presentation import inline_media

    cache = {}
    reader = lambda name: support.PNG_BYTES  # noqa: E731
    large = inline_media._asset("x.png", reader, len(support.PNG_BYTES), cache)
    small = inline_media._asset("x.png", reader, len(support.PNG_BYTES) - 1, cache)
    assert large is not None and small is None
    assert inline_media.inline_named(["x.png"], reader, max_bytes=len(support.PNG_BYTES), total=len(support.PNG_BYTES))["x.png"].startswith("data:image/png;base64,")


def test_rss_source_fetch_and_key():
    http = support.FakeHttp()
    http.add("https://example.com/feed.xml", (support.FIX / "rss.ok.xml").read_bytes(), content_type="application/rss+xml")
    result = rss.fetch_feed({"url": "https://example.com/feed.xml", "name": "订阅"}, http, deadline=time.monotonic() + 5)
    assert result["source"] == "rss" and result["key"].startswith("rss:example-com-")
    assert len(result["items"]) == 3
    assert result["items"][0]["author"] == "订阅" and result["items"][0]["owner_id"] == result["key"]
    assert "rss+xml" in rss.headers()["Accept"]


def test_bilibili_fetch_person_via_fake_http():
    http = support.standard_http()
    result = bilibili.fetch_person({"uid": "112200", "name": "UP甲"}, http, deadline=time.monotonic() + 5)
    assert result["source"] == "bilibili" and result["key"] == "bilibili:112200"
    assert len(result["items"]) == 3 and result["avatar_url"] == ""
    assert any("api.bilibili.com/x/space/arc/search" in url for url in http.calls)


# ---------------- 图片 ----------------

def test_images_sniff_and_normalize():
    assert images_pillow.sniff(support.PNG_BYTES) == "png"
    assert images_pillow.sniff(b"\xff\xd8\xff\xe0rest") == "jpg"
    assert images_pillow.sniff(b"RIFF1234WEBPVP8 ") == "webp"
    assert images_pillow.sniff(b"GIF89a") == ""
    assert images_pillow.sniff(b"") == ""
    small = support.PNG_BYTES
    out = images_pillow.normalize(small, "cover")
    assert len(out) <= len(small)
    assert images_pillow.sniff(out) in ("png", "jpg", "webp")
    avatar = images_pillow.normalize(support._png(size=(400, 400), color=(20, 120, 220)), "avatar")
    assert len(avatar) <= C.AVATAR_MAX_BYTES
    with pytest.raises(MediaError):
        images_pillow.normalize(b"not an image", "cover")
    with pytest.raises(MediaError):
        images_pillow.normalize(b"\xff\xd8\xff" + b"x" * (C.COVER_MAX_BYTES + 1), "cover")
    with pytest.raises(MediaError):
        images_pillow.normalize(b"\x89PNG\r\n\x1a\n" + b"broken", "cover")


# ---------------- paths / time / errors ----------------

def test_paths_validate_date_run_media():
    assert paths.validate_date_name("2026-06-10") == "2026-06-10"
    for bad in ("2026-6-10", "2026-02-30", "../2026-06-10", "2026-06-10/../x", " 2026-06-10", "20260610", ""):
        with pytest.raises(paths.PathError):
            paths.validate_date_name(bad)
    assert paths.validate_run_id("20260610-080000-abcdef01") == "20260610-080000-abcdef01"
    for bad in ("../x", "20260610-080000", "20260610-080000-ABCDEF01", "20260610-080000-abcdef0", "x/y"):
        with pytest.raises(paths.PathError):
            paths.validate_run_id(bad)
    assert paths.validate_media_file_name("a" * 40 + ".jpg") == "a" * 40 + ".jpg"
    for bad in ("a.jpg", "a" * 39 + ".jpg", "..%2Fx.jpg", "a" * 40 + ".gif", "../x.jpg"):
        with pytest.raises(paths.PathError):
            paths.validate_media_file_name(bad)
    assert paths.validate_snapshot_name("001.json") == "001.json"
    for bad in ("1.json", "0001.json", "001.txt", "../001.json"):
        with pytest.raises(paths.PathError):
            paths.validate_snapshot_name(bad)
    assert paths.validate_snapshot_rel_path("database/热榜/2026-06-10/001.json")
    assert paths.validate_snapshot_rel_path("database/up主/112200/2026-06-10/001.json")
    assert paths.validate_snapshot_rel_path("database/rss/example-com-abcd/2026-06-10/001.json")
    for bad in ("/database/热榜/2026-06-10/001.json", "database/../x/2026-06-10/001.json", "database/热榜/hot/2026-06-10/001.json", "etc/passwd", "database/up主/../../x/2026-06-10/001.json", "database/weibo/1/2026-06-10/001.json"):
        with pytest.raises(paths.PathError):
            paths.validate_snapshot_rel_path(bad)
    good_media = "covers/" + "a" * 40 + ".jpg"
    assert paths.validate_cover_rel_path(good_media)
    assert paths.validate_cover_rel_path("covers/_urls.json")
    for bad in ("covers/../a.jpg", "covers/a/b.jpg", "a.jpg", "covers/", "covers/a.jpg", "covers/" + "g" * 40 + ".jpg"):
        with pytest.raises(paths.PathError):
            paths.validate_cover_rel_path(bad)


def test_paths_safe_component_and_is_within(tmp_path):
    assert paths.safe_component("示例UP主") == "示例UP主"
    for bad in ("", ".", "..", "a/b", "a\\b", "x\x00y", "名字 ", " 名", "a.", "a ", "x" * 200):
        with pytest.raises(paths.PathError):
            paths.safe_component(bad)
    parent = tmp_path / "base"
    parent.mkdir()
    child = parent / "a" / "b"
    child.mkdir(parents=True)
    assert paths.is_within(parent, child) is True
    assert paths.is_within(parent, parent / ".." / "other") is False


def test_paths_snapshot_rel_structure_rules():
    # 热榜 4 段；up主/rss 5 段。多/少一段都必须被拒绝。
    with pytest.raises(paths.PathError):
        paths.validate_snapshot_rel_path("database/热榜/2026-06-10/001/002.json")
    with pytest.raises(paths.PathError):
        paths.validate_snapshot_rel_path("database/up主/112200/001.json")
    assert paths.hot_dir().name == "热榜"


def test_time_parsing_helpers():
    assert parse_iso_strict("2026-06-10T08:00:00+08:00").isoformat() == "2026-06-10T08:00:00+08:00"
    assert safe_timestamp("2026-06-10T08:00:00+08:00") > 0
    assert safe_timestamp("bad") == 0 and safe_timestamp("") == 0 and safe_timestamp(None) == 0
    # 以本机时区换算日期（CI runner 多为 UTC，不能硬编码 +08 结果）
    expected_local_date = datetime.fromisoformat("2026-06-09T16:30:00+00:00").astimezone().date().isoformat()
    assert local_date_of("2026-06-09T16:30:00+00:00") == expected_local_date
    # 无时区的 ISO 会按本机时区补齐；空串/坏串必须拒绝
    assert parse_iso_strict("2026-06-10T08:00:00").tzinfo is not None
    for bad in ("", "not-a-date", "2026-13-01T00:00:00+08:00", "2026-06-10T25:00:00+08:00"):
        with pytest.raises(TimeError):
            parse_iso_strict(bad)
    assert local_date_of("bad") == "" and local_date_of("") == ""
    assert shift_date("2026-06-10", -43) == "2026-04-28"
    assert shift_date("2026-06-10", 1) == "2026-06-11"


def test_error_codes_and_payload():
    samples = [
        (UsageError("坏参数"), "E_USAGE"),
        (ConfigError("坏配置"), "E_CONFIG"),
        (GateError("门禁", must_stop=True), "E_GATE"),
        (FetchError("抓取"), "E_FETCH"),
        (FetchAllError("全挂", extra={"run": "r1"}), "E_FETCH_ALL"),
        (SsrfError("地址"), "E_SSRF"),
        (RunExpiredError("过期"), "E_RUN_EXPIRED"),
        (IoError("io"), "E_IO"),
        (MediaError("图"), "E_MEDIA"),
    ]
    for exc, code in samples:
        assert errors.code_for(exc) == code
        payload = errors.error_payload(exc)
        assert payload["ok"] is False and payload["code"] == code and payload["error"] == str(exc)
    assert errors.code_for(OSError("x")) == "E_IO"
    assert errors.code_for(ValueError("x")) == "E_INTERNAL"
    assert errors.code_for(TimeError("x")) == "E_DB"
    payload = errors.error_payload(DailyBriefError("x", must_stop=True, detail={"a": 1}, extra={"run": "r", "ok": "nope"}))
    assert payload["must_stop"] is True and payload["detail"] == {"a": 1} and payload["run"] == "r"
    assert payload["ok"] is False  # extra 不能覆盖核心字段
    assert errors.error_payload(FetchAllError("x")).get("must_stop") is None
    assert isinstance(RunExpiredError("x"), DailyBriefError)
    assert PolicyError("x").code == "E_SSRF"