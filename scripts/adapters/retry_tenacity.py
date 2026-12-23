"""重试策略：tenacity 指数退避 + 抖动，尊重 Retry-After 与共享预算 deadline。"""
from __future__ import annotations

import random
import time
from typing import Any, Callable, Optional

from tenacity import Retrying, retry_if_exception

from ports.http import HttpStatusError, TransientHttpError
from shared import constants as C

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, TransientHttpError):
        return True
    if isinstance(exc, HttpStatusError):
        return exc.status in RETRY_STATUSES
    return False


def retry_call(
    func: Callable[[], Any],
    *,
    attempts: int = C.RETRY_ATTEMPTS,
    base: float = C.RETRY_BASE_SECONDS,
    cap: float = C.RETRY_CAP_SECONDS,
    deadline: Optional[float] = None,
    mono: Optional[Callable[[], float]] = None,
    sleep: Optional[Callable[[float], None]] = None,
    jitter: Optional[Callable[[], float]] = None,
    on_retry: Optional[Callable[[int, BaseException, float], None]] = None,
) -> Any:
    """执行 func，对可重试错误按指数退避重试；超过预算或尝试次数后抛出最后一次错误。"""
    now_fn = mono or time.monotonic
    sleep_fn = sleep or time.sleep
    jitter_fn = jitter or (lambda: random.uniform(0.5, 1.0))
    max_attempts = max(1, int(attempts))
    last_wait = 0.0

    def _stop(retry_state) -> bool:
        if retry_state.attempt_number >= max_attempts:
            return True
        if deadline is not None and now_fn() >= deadline:
            return True
        return False

    def _wait(retry_state) -> float:
        nonlocal last_wait
        attempt = max(1, int(retry_state.attempt_number))
        wait = min(float(cap), float(base) * (2 ** (attempt - 1))) * float(jitter_fn())
        exc = retry_state.outcome.exception() if retry_state.outcome is not None else None
        if isinstance(exc, HttpStatusError):
            retry_after = exc.retry_after()
            if retry_after is not None:
                wait = max(wait, min(float(retry_after), float(cap)))
        if deadline is not None:
            remaining = float(deadline) - now_fn()
            if remaining <= 0:
                last_wait = 0.0
                return 0.0
            wait = min(wait, remaining)
        last_wait = max(0.0, wait)
        return last_wait

    def _sleep(seconds: float) -> None:
        if seconds > 0:
            sleep_fn(seconds)

    def _before_sleep(retry_state) -> None:
        if on_retry is not None and retry_state.outcome is not None:
            exc = retry_state.outcome.exception()
            if isinstance(exc, BaseException):
                on_retry(int(retry_state.attempt_number), exc, last_wait)

    retrying = Retrying(
        stop=_stop,
        wait=_wait,
        sleep=_sleep,
        retry=retry_if_exception(is_retryable),
        before_sleep=_before_sleep,
        reraise=True,
    )
    for attempt in retrying:
        with attempt:
            return func()
    raise RuntimeError("unreachable")