"""HTTP 端口：传输层异常、响应值与客户端协议（不依赖任何第三方库）。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Protocol, runtime_checkable

from domain.errors import DailyBriefError


class HttpError(DailyBriefError):
    code = "E_FETCH"


class TransientHttpError(HttpError):
    """可重试：超时、连接重置、DNS 暂时失败等。"""


class HttpStatusError(HttpError):
    def __init__(self, status: int, url: str = "", headers: Optional[Mapping[str, str]] = None, message: str = ""):
        self.status = int(status)
        self.url = url
        self.headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        super().__init__(message or ("HTTP %d" % self.status))

    def retry_after(self, now: Optional[datetime] = None) -> Optional[float]:
        raw = self.headers.get("retry-after", "").strip()
        if not raw:
            return None
        try:
            value = float(raw)
            return value if value >= 0 else None
        except ValueError:
            pass
        try:
            target = parsedate_to_datetime(raw)
            if target is None:
                return None
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            return max(0.0, (target - current).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


class PolicyError(DailyBriefError):
    """URL / 目标地址 / 端口 / 协议 / 大小策略拒绝（对应 E_SSRF）。"""

    code = "E_SSRF"


@dataclass
class HttpResponse:
    status: int
    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)

    def decode_text(self) -> str:
        charset = ""
        content_type = self.header("content-type")
        for part in content_type.split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.strip().lower() == "charset":
                charset = value.strip().strip('"').lower()
        candidates = []
        if charset and charset not in ("latin-1", "latin1", "iso-8859-1"):
            candidates.append(charset)
        candidates.extend(["utf-8-sig", "utf-8"])
        for encoding in candidates:
            try:
                return self.body.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
        raise HttpError("响应解码失败（不是有效的 UTF-8 文本）")

    def json(self) -> Any:
        try:
            return json.loads(self.decode_text())
        except ValueError as exc:
            raise HttpError("响应不是有效的 JSON：%s" % exc) from exc


@runtime_checkable
class HttpClient(Protocol):
    def get(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = 12.0,
        max_bytes: int = 1024 * 1024,
        deadline: Optional[float] = None,
    ) -> HttpResponse: ...

    def close(self) -> None: ...