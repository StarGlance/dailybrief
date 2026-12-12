"""Fetch orchestration: fixture -> inbox -> cache -> safe network.

No module below this layer calls socket/urllib directly.  Every request returns
its mode so the page can distinguish live, cache, stale cache, and host bridge.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from models import DEGRADED_MODES, Item, SourceResult, now_iso, parse_iso_strict, safe_url
from paths import cache_dir, inbox_dir, safe_join
from safe_http import HttpError, HttpStatusError, PolicyError, get

CACHE_TTL = 30 * 60
CACHE_MAX_AGE = 7 * 24 * 3600
MAX_INBOX_BYTES = 2 * 1024 * 1024
MAX_INBOX_ITEMS = 100
MAX_TEXT = 2 * 1024 * 1024
MAX_PEOPLE_PER_RUN = 30
MAX_WORKERS = 6


class FetchError(RuntimeError):
    pass


@dataclass
class Fetched:
    data: Any = None
    text: str = ""
    mode: str = "live"
    fetched_at: str = field(default_factory=now_iso)
    degraded: bool = False
    source_url: str = ""


def _safe_key(value: str) -> str:
    text = re.sub(r"[^0-9A-Za-z_.-]", "_", str(value or "default"))[:80]
    return text or "default"


def _subject_hash(subject: str) -> str:
    return hashlib.sha1(str(subject or "default").encode("utf-8")).hexdigest()[:16]


def _inbox_name(source: str, subject: str) -> str:
    if source == "douyin_hot":
        return "douyin_hot.json"
    return "%s-%s.json" % (_safe_key(source), _subject_hash(subject))


def read_inbox(workspace: Path, source: str, subject: str = "") -> Optional[Dict[str, Any]]:
    path = inbox_dir(workspace) / _inbox_name(source, subject)
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > MAX_INBOX_BYTES:
        raise FetchError("宿主桥文件不合法")
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise FetchError("宿主桥文件无法读取：%s" % exc) from exc
    if not isinstance(data, dict):
        raise FetchError("宿主桥文件必须是对象")
    if data.get("ok") is False:
        raise FetchError(str(data.get("error") or "宿主桥标记为失败")[:300])
    required = ("schema_version", "producer", "source", "subject", "generated_at", "expires_at", "items")
    if any(key not in data for key in required):
        raise FetchError("宿主桥缺少必要字段")
    if data.get("schema_version") != 1:
        raise FetchError("宿主桥 schema 版本不支持")
    if str(data.get("source") or "") != source:
        raise FetchError("宿主桥来源不匹配")
    if str(data.get("subject") or "") != str(subject or ""):
        raise FetchError("宿主桥关注对象不匹配")
    if not isinstance(data.get("producer"), str) or not data["producer"].strip():
        raise FetchError("宿主桥 producer 不合法")
    if not str(data.get("generated_at") or "").strip() or not str(data.get("expires_at") or "").strip():
        raise FetchError("宿主桥缺少生成时间或有效期")
    try:
        generated = parse_iso_strict(str(data.get("generated_at") or ""))
        expires = parse_iso_strict(str(data.get("expires_at") or ""))
    except Exception as exc:
        raise FetchError("宿主桥时间不合法") from exc
    now_ts = time.time()
    if generated.timestamp() > now_ts + 300:
        raise FetchError("宿主桥生成时间在未来")
    if expires.timestamp() <= now_ts:
        raise FetchError("宿主桥数据已过期")
    if expires < generated:
        raise FetchError("宿主桥有效期不合法")
    if expires.timestamp() - generated.timestamp() > 24 * 3600:
        raise FetchError("宿主桥有效期超过 24 小时")
    items = data.get("items")
    if not isinstance(items, list) or len(items) > MAX_INBOX_ITEMS:
        raise FetchError("宿主桥条目数量不合法")
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise FetchError("宿主桥条目不是对象")
        title = str(item.get("title") or "").strip()
        if not title or len(title) > 161:
            raise FetchError("宿主桥条目标题不合法")
        if len(str(item.get("summary") or "")) > 241:
            raise FetchError("宿主桥条目摘要过长")
        url = str(item.get("url") or "")
        if url and not safe_url(url):
            raise FetchError("宿主桥条目 URL 不合法")
        if item.get("cover") and not safe_url(item["cover"]):
            raise FetchError("宿主桥封面 URL 不合法")
        if item.get("published_at"):
            parse_iso_strict(str(item["published_at"]))
    try:
        path.unlink()
    except OSError:
        pass
    return data


class Fetcher:
    def __init__(
        self,
        workspace: Path,
        spec: Any,
        config: Optional[Dict[str, Any]] = None,
        budget: float = 90.0,
    ):
        self.workspace = workspace
        self.spec = spec
        self.config = config or {}
        self.allow_http = bool((self.config.get("security") or {}).get("allow_insecure_http", False))
        # One soft budget for all live text fetches in a run.  Images have their
        # own budget; this prevents 100 accounts * 2 retries from running wild.
        self.deadline = time.monotonic() + float(budget)

    def expired(self) -> bool:
        return time.monotonic() >= self.deadline

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def _fixture_path(self, name: str) -> Path:
        base = Path(self.spec.fixtures).expanduser().resolve()
        if not base.exists() or not base.is_dir():
            raise FetchError("fixture 目录不存在")
        safe_name = Path(str(name)).name
        if safe_name != str(name):
            raise FetchError("fixture 文件名不合法")
        return safe_join(base, safe_name)

    def _cache_path(self, source: str, url: str, suffix: str) -> Path:
        key = hashlib.sha1(("%s|%s" % (source, url)).encode("utf-8")).hexdigest()[:24]
        return cache_dir(self.workspace) / ("%s-%s%s" % (_safe_key(source), key, suffix))

    def _read_cache(self, path: Path) -> Optional[Dict[str, Any]]:
        if not path.exists() or path.is_symlink():
            return None
        try:
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and "payload" in data:
                if data.get("schema_version") != 1:
                    return None
                return data
            # V3 cache compatibility: treat the raw payload as cached content.
            return {
                "schema_version": 1,
                "fetched_at": now_iso(),
                "expires_at": now_iso(),
                "payload": data,
            }
        except (OSError, ValueError):
            return None

    def _write_cache(self, path: Path, url: str, payload: Any, headers: Optional[Dict[str, str]] = None) -> None:
        now = time.time()
        data = {
            "schema_version": 1,
            "source_url": url[:2048],
            "fetched_at": now_iso(),
            "expires_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now + CACHE_TTL)),
            "etag": (headers or {}).get("etag", "")[:200],
            "last_modified": (headers or {}).get("last-modified", "")[:200],
            "payload": payload,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass

    def _cached(
        self,
        cache_path: Path,
        check: Callable[[Any], Any],
        mode: str,
        force_fresh: bool = False,
    ) -> Optional[Fetched]:
        data = self._read_cache(cache_path)
        if data is None:
            return None
        try:
            payload = check(data.get("payload"))
        except Exception:
            return None
        fetched_at = str(data.get("fetched_at") or now_iso())
        expires_at = str(data.get("expires_at") or "")
        try:
            age = time.time() - parse_iso_strict(fetched_at).timestamp()
        except Exception:
            age = CACHE_MAX_AGE + 1
        if age > CACHE_MAX_AGE:
            return None
        stale = True
        if expires_at:
            try:
                stale = parse_iso_strict(expires_at).timestamp() <= time.time()
            except Exception:
                stale = True
        if force_fresh:
            stale = False
        return Fetched(
            data=payload if isinstance(payload, (dict, list)) else None,
            text=payload if isinstance(payload, str) else "",
            mode=(
                "offline"
                if mode == "offline"
                else ("revalidated" if mode == "revalidated" else ("stale-cache" if stale else "cache"))
            ),
            fetched_at=fetched_at,
            degraded=bool(stale or mode == "offline"),
            source_url=str(data.get("source_url") or ""),
        )

    def _request(self, url: str, headers: Optional[Dict[str, str]], max_bytes: int) -> Any:
        if self.expired():
            raise FetchError("本次抓取总预算用尽")
        response = get(
            url,
            headers=headers,
            timeout=12,
            max_bytes=max_bytes,
            deadline=self.deadline,
            allow_http=self.allow_http,
        )
        return response

    def _load_fixture(self, fixture_name: str, as_json: bool) -> Any:
        path = self._fixture_path(fixture_name)
        if not path.exists():
            raise FetchError("fixture 不存在")
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise FetchError("fixture 无法读取") from exc
        if not as_json:
            return raw
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise FetchError("fixture 无法读取") from exc
        if isinstance(data, dict) and data.get("ok") is False:
            raise FetchError(str(data.get("error") or "fixture 标记为失败"))
        return data

    def _fetch(
        self,
        *,
        as_json: bool,
        url: str,
        fixture_name: str,
        source: str,
        check: Callable[[Any], Any],
        headers: Optional[Dict[str, str]],
        cache_key: str,
        inbox_subject: str,
        max_bytes: int,
        fail_msg: str,
    ) -> Fetched:
        """Shared skeleton: fixture -> inbox -> cache/offline -> network -> fallback."""
        if self.spec.fixtures:
            payload = check(self._load_fixture(fixture_name, as_json))
            return Fetched(
                data=payload if as_json else None,
                text="" if as_json else payload,
                mode="fixture",
                source_url=url,
            )

        # RSS inbox is intentionally unsupported; the bridge contract is only
        # for JSON sources.  Do not silently reinterpret JSON as XML.
        if as_json or source != "rss":
            inbox = read_inbox(self.workspace, source, inbox_subject)
            if inbox is not None:
                if as_json:
                    return Fetched(data=check(inbox), mode="inbox", source_url=url)
                text = json.dumps({"items": inbox.get("items") or []}, ensure_ascii=False)
                return Fetched(text=check(text), mode="inbox", source_url=url)

        cache_path = self._cache_path(cache_key or source, url, ".json" if as_json else ".txt")
        if self.spec.offline:
            cached = self._cached(cache_path, check, "offline")
            if cached is not None:
                return cached
            raise FetchError("离线模式且没有缓存：%s" % source)

        raw = self._read_cache(cache_path)
        request_headers: Dict[str, str] = dict(headers or {})
        if raw is not None:
            etag = str(raw.get("etag") or "")
            modified = str(raw.get("last_modified") or "")
            if etag:
                request_headers["If-None-Match"] = etag
            if modified:
                request_headers["If-Modified-Since"] = modified

        try:
            response = self._request(url, request_headers, max_bytes)
            if int(getattr(response, "status", 200) or 200) == 304:
                cached = self._cached(cache_path, check, "revalidated", force_fresh=True)
                if cached is not None:
                    return cached
                raise FetchError("服务端返回 304 但没有可用缓存")
            payload = check(json.loads(response.text) if as_json else response.text)
            self._write_cache(cache_path, url, payload, response.headers)
            return Fetched(
                data=payload if as_json else None,
                text="" if as_json else payload,
                mode="live",
                source_url=response.final_url,
            )
        except Exception as exc:
            if isinstance(exc, PolicyError):
                # A policy block is a security/config error: never hide it
                # behind stale content or a different exception type.
                raise
            cached = self._cached(cache_path, check, "cache")
            if cached is not None:
                return cached
            if isinstance(exc, HttpStatusError):
                raise
            if isinstance(exc, FetchError):
                raise
            if isinstance(exc, HttpError):
                # Transient network errors must reach with_retry, which owns
                # the retry policy; wrapping them here disabled every retry.
                raise
            raise FetchError(fail_msg) from exc

    def with_retry(
        self,
        fn: Callable[[], Any],
        attempts: int = 3,
        base: float = 0.8,
        cap: float = 6.0,
    ) -> Any:
        """Retry only transient failures: 408/425/429/5xx and retryable network errors."""
        last: Optional[Exception] = None
        for attempt in range(max(1, int(attempts))):
            try:
                return fn()
            except PolicyError:
                raise
            except HttpStatusError as exc:
                if exc.status not in (408, 425, 429, 500, 502, 503, 504):
                    raise
                last = exc
                delay = min(cap, base * (2 ** attempt)) * (0.8 + random.random() * 0.4)
                retry_after = str((exc.headers or {}).get("retry-after") or "").strip()
                if retry_after.isdigit():
                    delay = max(delay, min(30.0, float(retry_after)))
                if self.expired():
                    raise
                time.sleep(delay)
            except FetchError:
                raise
            except HttpError as exc:
                if not getattr(exc, "retryable", False):
                    raise
                last = exc
                if self.expired():
                    raise
                time.sleep(min(cap, base * (2 ** attempt)))
            except Exception as exc:
                last = exc
                if self.expired():
                    raise
                time.sleep(min(cap, base * (2 ** attempt)))
        raise last or FetchError("重试次数用尽")

    def get_json(
        self,
        url: str,
        fixture_name: str,
        source: str,
        validator: Optional[Callable[[Any], Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        cache_key: str = "",
        inbox_subject: str = "",
    ) -> Fetched:
        def check(data: Any) -> Any:
            if validator is not None and not validator(data):
                raise FetchError("响应不是预期结构")
            return data

        return self._fetch(
            as_json=True, url=url, fixture_name=fixture_name, source=source, check=check,
            headers=headers, cache_key=cache_key, inbox_subject=inbox_subject,
            max_bytes=8 * 1024 * 1024, fail_msg="响应不是合法 JSON",
        )

    def get_text(
        self,
        url: str,
        fixture_name: str,
        source: str,
        validator: Optional[Callable[[str], Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        cache_key: str = "",
        inbox_subject: str = "",
    ) -> Fetched:
        def check(text: str) -> str:
            if len(text.encode("utf-8")) > MAX_TEXT:
                raise FetchError("响应文本过大")
            if validator is not None and not validator(text):
                raise FetchError("响应不是预期结构")
            return text

        return self._fetch(
            as_json=False, url=url, fixture_name=fixture_name, source=source, check=check,
            headers=headers, cache_key=cache_key, inbox_subject=inbox_subject,
            max_bytes=MAX_TEXT, fail_msg="响应读取失败",
        )


def gather_people(
    source: str,
    people: List[Dict[str, Any]],
    worker: Callable[[Dict[str, Any]], Any],
    unit: str = "人",
) -> SourceResult:
    """Shared per-person orchestration for Bilibili/RSS.

    Caps at MAX_PEOPLE_PER_RUN, runs a thread pool (<= MAX_WORKERS), isolates
    per-person failures, and aggregates modes/errors/skipped into one result.
    worker(person) -> (items, mode, fetched_at, error, budget_skipped).
    """
    if not people:
        return SourceResult(source=source, ok=True, items=[], checked_at=now_iso(), mode="not-configured")
    targets = people[:MAX_PEOPLE_PER_RUN]
    skipped = len(people) - len(targets)
    errors: List[str] = []
    if skipped:
        errors.append("关注数 %d 超过单次上限 %d，本次只抓前 %d 个；其余请减少关注或分次运行" % (len(people), MAX_PEOPLE_PER_RUN, MAX_PEOPLE_PER_RUN))
    all_items: List[Item] = []
    modes: List[str] = []
    fetched_times: List[str] = []
    budget_skipped = 0
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(targets))) as pool:
        for items, mode, fetched_at, error, skip in pool.map(worker, targets):
            budget_skipped += skip
            if error:
                errors.append(error)
                continue
            all_items.extend(items)
            if mode:
                modes.append(mode)
            if fetched_at:
                fetched_times.append(fetched_at)
    if budget_skipped:
        errors.append("本次抓取总预算用尽，%d 个%s未抓" % (budget_skipped, unit))
    counts = Counter(modes)
    if not counts:
        final_mode = "unknown"
    elif len(counts) == 1:
        final_mode = next(iter(counts))
    else:
        final_mode = "mixed"
    return SourceResult(
        source=source,
        ok=bool(all_items) or not errors,
        items=all_items,
        error="；".join(errors[:3]),
        checked_at=now_iso(),
        degraded=any(mode in DEGRADED_MODES for mode in modes),
        mode=final_mode,
        mode_counts=dict(counts),
        fetched_at=max(fetched_times) if fetched_times else "",
        skipped=skipped + budget_skipped,
    )
