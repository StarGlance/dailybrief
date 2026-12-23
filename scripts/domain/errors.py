"""统一结构化错误与结果字典。"""
from __future__ import annotations

from typing import Any, Dict, Optional


class DailyBriefError(Exception):
    """所有预期领域错误的基类。"""

    code = "E_INTERNAL"
    exit_code = 2

    def __init__(self, message: str = "", *, code: Optional[str] = None, detail: Optional[Dict[str, Any]] = None, must_stop: bool = False, extra: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        if code:
            self.code = code
        self.detail = dict(detail or {})
        self.extra = dict(extra or {})
        self.must_stop = bool(must_stop)


class UsageError(DailyBriefError):
    code = "E_USAGE"


class ConfigError(DailyBriefError):
    code = "E_CONFIG"


class GateError(DailyBriefError):
    code = "E_GATE"


class FetchError(DailyBriefError):
    code = "E_FETCH"


class FetchAllError(DailyBriefError):
    code = "E_FETCH_ALL"


class SsrfError(DailyBriefError):
    code = "E_SSRF"


class RunExpiredError(DailyBriefError):
    code = "E_RUN_EXPIRED"


class RunStaleError(DailyBriefError):
    code = "E_RUN_STALE"


class BusyError(DailyBriefError):
    code = "E_BUSY"


class DatabaseError(DailyBriefError):
    code = "E_DB"


class IoError(DailyBriefError):
    code = "E_IO"


class MediaError(DailyBriefError):
    code = "E_MEDIA"


class SchemaError(DatabaseError):
    """Schema 校验失败（映射到 E_DB）。"""


class RenderError(IoError):
    """页面构建/写出失败（映射到 E_IO）。"""


class SearchError(IoError):
    """搜索页构建失败（映射到 E_IO）。"""


CODE_EXIT = 2


def code_for(exc: BaseException) -> str:
    if isinstance(exc, DailyBriefError):
        return exc.code
    if isinstance(exc, TimeError):
        return "E_DB"
    if isinstance(exc, OSError):
        return "E_IO"
    return "E_INTERNAL"


def error_payload(exc: BaseException) -> Dict[str, Any]:
    code = code_for(exc)
    if isinstance(exc, DailyBriefError):
        message = str(exc)
        payload: Dict[str, Any] = {"ok": False, "code": code, "error": message}
        if exc.must_stop:
            payload["must_stop"] = True
        if exc.detail:
            payload["detail"] = exc.detail
        for key, value in getattr(exc, "extra", {}).items():
            payload.setdefault(key, value)
        return payload
    if isinstance(exc, TimeError):
        return {"ok": False, "code": "E_DB", "error": str(exc)}
    if isinstance(exc, OSError):
        return {"ok": False, "code": "E_IO", "error": str(exc)}
    return {"ok": False, "code": "E_INTERNAL", "error": "内部错误：%s：%s" % (type(exc).__name__, exc)}


# 延迟到函数内 import 以避免 domain 与 shared 的初始化顺序问题
from shared.time import TimeError  # noqa: E402