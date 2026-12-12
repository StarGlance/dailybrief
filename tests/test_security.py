from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import doctor  # noqa: E402
import fetch  # noqa: E402
import safe_http  # noqa: E402
from config import _load_defaults  # noqa: E402
from fetch import Fetcher, _inbox_name, read_inbox  # noqa: E402
from models import ReportSpec, now_iso  # noqa: E402
from paths import backups_dir, ensure_dirs, resolve_snapshot  # noqa: E402
from safe_http import HttpError, PolicyError, Response, get  # noqa: E402


class HttpSecurityTests(unittest.TestCase):
    def test_default_http_and_ports_rejected(self):
        for url in ("http://example.com/", "https://example.com:8443/"):
            with self.assertRaises(PolicyError):
                safe_http._parse_url(url)
        self.assertEqual(safe_http._parse_url("https://example.com/")[0], "https")
        self.assertEqual(safe_http._parse_url("http://example.com/", allow_http=True)[0], "http")

    def test_credentials_rejected(self):
        with self.assertRaises(PolicyError):
            safe_http._parse_url("https://user:pass@example.com/")

    def test_private_and_loopback_blocked_before_connect(self):
        with mock.patch("safe_http.socket.create_connection", side_effect=AssertionError("must not connect")):
            for url in ("https://127.0.0.1/", "https://localhost/", "https://169.254.169.254/", "https://[::1]/"):
                with self.assertRaises(PolicyError):
                    get(url, timeout=2)

    def test_query_string_reaches_request_target(self):
        seen = []

        class FakeResponse:
            status = 200
            sent = False

            def getheaders(self):
                return [("Content-Type", "application/json")]

            def read(self, _n=-1):
                if self.sent:
                    return b""
                self.sent = True
                return b"{}"

        class FakeConnection:
            sock = None

            def __init__(self, host, port, ip, timeout):
                self.host = host
                self.port = port
                self.path = ""

            def connect(self):
                pass

            def putrequest(self, method, path, **kwargs):
                self.path = path

            def putheader(self, key, value):
                pass

            def endheaders(self):
                pass

            def getresponse(self):
                seen.append(self.path)
                return FakeResponse()

            def close(self):
                pass

        with mock.patch("safe_http.resolve_public", return_value=["93.184.216.34"]), mock.patch(
            "safe_http._PinnedHTTPSConnection", FakeConnection
        ):
            safe_http._request_once(
                "https://example.com/feed?category=ai%20ml&x=1", False, None, 2, None, 1024
            )
        self.assertEqual(seen, ["/feed?category=ai%20ml&x=1"])

    def test_redirect_is_revalidated(self):
        calls = []

        def fake_request(url, allow_http, headers, timeout, deadline, max_bytes):
            calls.append(url)
            if len(calls) == 1:
                return Response(302, {"location": "https://127.0.0.1/"}, b"", "", url)
            raise PolicyError("blocked internal redirect")

        with mock.patch("safe_http._request_once", side_effect=fake_request):
            with self.assertRaises(PolicyError):
                get("https://example.com/")
        self.assertEqual(calls, ["https://example.com/", "https://127.0.0.1/"])


class PathAndInboxSecurityTests(unittest.TestCase):
    def test_snapshot_traversal_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            folder = backups_dir(workspace)
            good = folder / "news-20261202-120000.db"
            good.write_bytes(b"x")
            self.assertEqual(resolve_snapshot(folder, good.name, "db"), good.resolve())
            for bad in ("../../x", "/tmp/x", "..\\x", "news-x.db"):
                with self.assertRaises(Exception):
                    resolve_snapshot(folder, bad, "db")
            outside = Path(tmp) / "outside.db"
            outside.write_bytes(b"x")
            link = folder / "news-20261202-130000.db"
            try:
                link.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("当前环境不允许创建符号链接")
            with self.assertRaises(Exception):
                resolve_snapshot(folder, link.name, "db")

    def test_inbox_valid_expired_and_subject(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            subject = "1000001"
            path = workspace / ".news-summary" / "inbox" / _inbox_name("bilibili", subject)
            good = {
                "schema_version": 1,
                "producer": "host-bridge",
                "source": "bilibili",
                "subject": subject,
                "generated_at": now_iso(),
                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                "items": [
                    {
                        "title": "测试条目",
                        "url": "https://example.com/v",
                        "published_at": now_iso(),
                        "summary": "摘要",
                    }
                ],
            }
            path.write_text(json.dumps(good, ensure_ascii=False), encoding="utf-8")
            data = read_inbox(workspace, "bilibili", subject)
            self.assertEqual(data["items"][0]["title"], "测试条目")
            self.assertFalse(path.exists())

            expired = dict(good)
            expired["expires_at"] = "2000-01-01T00:00:00+00:00"
            path.write_text(json.dumps(expired, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(fetch.FetchError):
                read_inbox(workspace, "bilibili", subject)

            bad_subject = dict(good)
            bad_subject["subject"] = "other"
            bad_subject["expires_at"] = "2099-01-01T00:00:00+00:00"
            path.write_text(json.dumps(bad_subject, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(fetch.FetchError):
                read_inbox(workspace, "bilibili", subject)

            future = dict(good)
            future["generated_at"] = "2099-01-01T00:00:00+00:00"
            future["expires_at"] = "2099-01-02T00:00:00+00:00"
            path.write_text(json.dumps(future, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(fetch.FetchError):
                read_inbox(workspace, "bilibili", subject)

            too_long = dict(good)
            too_long["expires_at"] = (datetime.now(timezone.utc) + timedelta(hours=25)).isoformat()
            path.write_text(json.dumps(too_long, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(fetch.FetchError):
                read_inbox(workspace, "bilibili", subject)

    def test_store_restore_traversal(self):
        from store import Store

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.init()
            with self.assertRaises(Exception):
                store.restore("../../outside.db")


class CacheSecurityTests(unittest.TestCase):
    def test_cache_mode_and_stale_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            fetcher = Fetcher(workspace, ReportSpec(), {"security": {"allow_insecure_http": False}})
            url = "https://example.com/data.json"
            response = Response(200, {"content-type": "application/json"}, b'{"value": 1}', "application/json", url)
            with mock.patch("fetch.get", return_value=response):
                first = fetcher.get_json(url, "none.json", "douyin_hot")
            self.assertEqual(first.mode, "live")
            with mock.patch("fetch.get", side_effect=HttpError("down")):
                second = fetcher.get_json(url, "none.json", "douyin_hot")
            self.assertEqual(second.mode, "cache")
            self.assertFalse(second.degraded)
            cache_files = list((workspace / ".news-summary" / "cache").glob("douyin_hot-*.json"))
            self.assertEqual(len(cache_files), 1)
            data = json.loads(cache_files[0].read_text(encoding="utf-8"))
            data["expires_at"] = "2000-01-01T00:00:00+00:00"
            cache_files[0].write_text(json.dumps(data), encoding="utf-8")
            with mock.patch("fetch.get", side_effect=HttpError("down")):
                third = fetcher.get_json(url, "none.json", "douyin_hot")
            self.assertEqual(third.mode, "stale-cache")


class CleanupTests(unittest.TestCase):
    def test_cleanup_dry_run_and_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            out_dir = workspace / "out"
            old_archive = out_dir / "归档" / "信息总结-2020-01-01.html"
            old_archive.parent.mkdir(parents=True, exist_ok=True)
            old_archive.write_text("old", encoding="utf-8")
            cover = workspace / ".news-summary" / "covers" / "old.jpg"
            cover.write_bytes(b"x")
            old_time = time.time() - 90 * 24 * 3600
            import os

            os.utime(cover, (old_time, old_time))
            for index in range(12):
                name = "news-202001%02d-000000.db" % (index + 1)
                (backups_dir(workspace) / name).write_bytes(b"x")
            config = _load_defaults()
            dry = doctor.cleanup(workspace, config=config, dry_run=True, out=str(out_dir))
            self.assertTrue(dry["dry_run"])
            self.assertGreaterEqual(dry["archives"], 1)
            self.assertGreaterEqual(dry["covers"], 1)
            self.assertTrue(old_archive.exists())
            done = doctor.cleanup(workspace, config=config, dry_run=False, out=str(out_dir))
            self.assertFalse(old_archive.exists())
            self.assertFalse(cover.exists())
            self.assertGreaterEqual(done["backups"], 2)


class RetryAndConditionalTests(unittest.TestCase):
    def test_cache_older_than_max_age_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            fetcher = Fetcher(workspace, ReportSpec(), {"security": {"allow_insecure_http": False}})
            path = workspace / ".news-summary" / "cache" / "old.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "source_url": "https://example.com/data.json",
                        "fetched_at": "2020-01-01T00:00:00+00:00",
                        "expires_at": "2020-01-01T00:00:00+00:00",
                        "payload": {"value": 1},
                    }
                ),
                encoding="utf-8",
            )
            self.assertIsNone(fetcher._cached(path, lambda payload: payload, "cache"))

    def test_with_retry_retries_transient_status(self):
        from safe_http import HttpStatusError

        with tempfile.TemporaryDirectory() as tmp:
            fetcher = Fetcher(Path(tmp), ReportSpec(), {}, budget=5)
            calls = {"count": 0}

            def flaky():
                calls["count"] += 1
                if calls["count"] == 1:
                    raise HttpStatusError(429, {"retry-after": "0"}, "https://example.com/")
                return "ok"

            with mock.patch("fetch.time.sleep", return_value=None):
                self.assertEqual(fetcher.with_retry(flaky, attempts=2, base=0.01), "ok")
            self.assertEqual(calls["count"], 2)

    def test_with_retry_does_not_retry_permanent_status(self):
        from safe_http import HttpStatusError

        with tempfile.TemporaryDirectory() as tmp:
            fetcher = Fetcher(Path(tmp), ReportSpec(), {}, budget=5)
            calls = {"count": 0}

            def broken():
                calls["count"] += 1
                raise HttpStatusError(404, {}, "https://example.com/")

            with self.assertRaises(HttpStatusError):
                fetcher.with_retry(broken, attempts=3, base=0.01)
            self.assertEqual(calls["count"], 1)

    def test_with_retry_retries_transient_network_error(self):
        from safe_http import TransientHttpError

        with tempfile.TemporaryDirectory() as tmp:
            fetcher = Fetcher(Path(tmp), ReportSpec(), {}, budget=5)
            calls = {"count": 0}

            def flaky():
                calls["count"] += 1
                raise TransientHttpError("网络连接失败")

            with mock.patch("fetch.time.sleep", return_value=None):
                with self.assertRaises(TransientHttpError):
                    fetcher.with_retry(flaky, attempts=3, base=0.01)
            self.assertEqual(calls["count"], 3)

    def test_with_retry_does_not_retry_permanent_network_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            fetcher = Fetcher(Path(tmp), ReportSpec(), {}, budget=5)
            calls = {"count": 0}

            def broken():
                calls["count"] += 1
                raise HttpError("响应超过 8 字节")

            with self.assertRaises(HttpError):
                fetcher.with_retry(broken, attempts=3, base=0.01)
            self.assertEqual(calls["count"], 1)

    def test_fetch_does_not_wrap_transient_network_error(self):
        from safe_http import TransientHttpError

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            fetcher = Fetcher(workspace, ReportSpec(), {"security": {"allow_insecure_http": False}})
            with mock.patch("fetch.get", side_effect=TransientHttpError("网络连接失败")):
                with self.assertRaises(TransientHttpError):
                    fetcher.get_json("https://example.com/data.json", "none.json", "douyin_hot")

    def test_policy_error_is_not_served_from_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            fetcher = Fetcher(workspace, ReportSpec(), {"security": {"allow_insecure_http": False}})
            url = "https://example.com/data.json"
            response = Response(200, {"content-type": "application/json"}, b'{"value": 1}', "application/json", url)
            with mock.patch("fetch.get", return_value=response):
                fetcher.get_json(url, "none.json", "douyin_hot")
            with mock.patch("fetch.get", side_effect=PolicyError("目标地址不允许")):
                with self.assertRaises(PolicyError):
                    fetcher.get_json(url, "none.json", "douyin_hot")

    def test_conditional_request_uses_cache_on_304(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ensure_dirs(workspace)
            fetcher = Fetcher(workspace, ReportSpec(), {"security": {"allow_insecure_http": False}})
            url = "https://example.com/data.json"
            seeded = Response(200, {"etag": '"abc"'}, b'{"value": 1}', "application/json", url)
            with mock.patch.object(fetcher, "_request", return_value=seeded):
                fetcher.get_json(url, "none.json", "douyin_hot")
            not_modified = Response(304, {}, b"", "", url)
            with mock.patch.object(fetcher, "_request", return_value=not_modified) as patched:
                fetched = fetcher.get_json(url, "none.json", "douyin_hot")
            self.assertEqual(fetched.mode, "revalidated")
            self.assertFalse(fetched.degraded)
            sent_headers = patched.call_args[0][1]
            self.assertIn("If-None-Match", sent_headers)


if __name__ == "__main__":
    unittest.main()
