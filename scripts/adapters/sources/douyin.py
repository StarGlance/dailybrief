"""抖音热榜来源适配器（请求形状、响应 Schema 与新鲜度校验）。"""
from __future__ import annotations

import email.utils
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from urllib.parse import quote

from domain.models import Item, item_to_wire, normalize_many
from ports.http import HttpError
from shared import constants as limits

SOURCE = "douyin_hot"
_BEIJING_TZ = timezone(timedelta(hours=8))
HOT_URL = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"
HOT_NAME = "抖音热榜"
MAX_HOT_AGE_SECONDS = 6 * 3600
MAX_CLOCK_SKEW_SECONDS = 15 * 60


def headers() -> Dict[str, str]:
    return {"Accept": "application/json, text/plain, */*", "Accept-Language": "zh-CN,zh;q=0.9"}


def valid(data: Any) -> bool:
    if not isinstance(data, dict) or data.get("status_code") != 0:
        return False
    rows = data.get("word_list")
    return isinstance(rows, list) and all(isinstance(row, dict) for row in rows)


def rows(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    payload = data.get("word_list") or []
    return list(payload) if isinstance(payload, list) else []


def parse(data: Dict[str, Any]) -> List[Item]:
    items = normalize_many(rows(data)[: limits.HOT_ITEMS_FETCH], SOURCE)
    for item in items:
        if not item.url and item.title:
            item.url = "https://www.douyin.com/search/%s" % quote(item.title)
    return items


def _active_timestamp(value: Any) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value or "").strip()
    if not text:
        raise ValueError("active_time 为空")
    try:
        return float(text)
    except ValueError:
        pass
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        # 该接口的 active_time 是北京时间且不带时区，不能随运行机器时区漂移。
        parsed = parsed.replace(tzinfo=_BEIJING_TZ)
    return parsed.timestamp()


def _check_freshness(data: Dict[str, Any], response: Any) -> None:
    if "active_time" not in data:
        raise HttpError("抖音热榜缺少 active_time，无法确认不是陈旧缓存")
    try:
        active_ts = _active_timestamp(data.get("active_time"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise HttpError("抖音热榜 active_time 无法解析") from exc
    now_ts = time.time()
    reference_ts = now_ts
    date_header = response.headers.get("Date") or response.headers.get("date")
    if date_header:
        try:
            parsed = email.utils.parsedate_to_datetime(str(date_header))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            reference_ts = parsed.timestamp()
        except (TypeError, ValueError, OverflowError) as exc:
            raise HttpError("抖音热榜响应 Date 无法解析") from exc
        if reference_ts < now_ts - MAX_HOT_AGE_SECONDS or reference_ts > now_ts + MAX_CLOCK_SKEW_SECONDS:
            raise HttpError("抖音热榜响应时间明显陈旧或异常")
    if active_ts < reference_ts - MAX_HOT_AGE_SECONDS or active_ts > reference_ts + MAX_CLOCK_SKEW_SECONDS:
        raise HttpError("抖音热榜 active_time 明显陈旧或异常，拒绝当作实时成功")


def fetch_hot(http: Any, *, deadline: float) -> Dict[str, Any]:
    response = http.get(HOT_URL, headers=headers(), timeout=limits.REQUEST_TIMEOUT, max_bytes=limits.MAX_JSON_BYTES, deadline=deadline)
    data = response.json()
    if not valid(data):
        raise HttpError("抖音热榜接口返回错误或响应结构不符合约定")
    _check_freshness(data, response)
    items = parse(data)
    return {
        "source": SOURCE,
        "key": "hot",
        "name": HOT_NAME,
        "items": [item_to_wire(item) for item in items],
        "avatar_url": "",
    }
