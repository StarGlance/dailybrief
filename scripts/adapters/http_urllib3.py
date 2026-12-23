"""HTTP 传输适配器：urllib3 连接池 + 每个目标 IP 单独钉扎（SNI/证书仍按原主机名）。"""
from __future__ import annotations

import socket
import threading
import time
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urljoin

import urllib3
from urllib3.connection import HTTPSConnection as _HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool

from adapters import ssrf_policy
from ports.clock import SystemClock
from ports.http import HttpError, HttpResponse, HttpStatusError, PolicyError, TransientHttpError
from shared import constants as C

_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CROSS_ORIGIN_SAFE_HEADERS = frozenset({"user-agent", "accept", "accept-encoding", "connection"})


def _host_header(target: ssrf_policy.Target) -> str:
    host = "[%s]" % target.host if ":" in target.host else target.host
    return host if target.port == 443 else "%s:%d" % (host, target.port)


def _pinned_connection_class(ip: str):
    class _PinnedHTTPSConnection(_HTTPSConnection):
        _pinned_ip = ip

        def __init__(self, host=None, *args, **kwargs):
            super().__init__(host, *args, **kwargs)
            # urllib3 2.x：_dns_host 只决定 TCP 连接地址；TLS 的 SNI 与证书校验用原主机名
            self._dns_host = ip
            self.server_hostname = host

    _PinnedHTTPSConnection.__name__ = "PinnedHTTPSConnection"
    return _PinnedHTTPSConnection


class Urllib3HttpClient:
    def __init__(
        self,
        resolver: Optional[Any] = None,
        clock: Optional[Any] = None,
        sleep: Optional[Any] = None,
        user_agent: str = C.USER_AGENT,
        max_redirects: int = C.MAX_REDIRECTS,
        mono: Optional[Any] = None,
    ):
        self._resolver = resolver
        self._clock = clock or SystemClock()
        self._sleep = sleep or time.sleep
        self._mono = mono or self._clock.monotonic
        self.user_agent = user_agent
        self.max_redirects = int(max_redirects)
        self._pools: Dict[Tuple[str, int, str], HTTPSConnectionPool] = {}
        self._pool_lock = threading.Lock()

    def close(self) -> None:
        with self._pool_lock:
            pools = list(self._pools.values())
            self._pools.clear()
        for pool in pools:
            try:
                pool.close()
            except Exception:
                pass

    def _pool(self, host: str, port: int, ip: str) -> HTTPSConnectionPool:
        key = (host, port, ip)
        with self._pool_lock:
            pool = self._pools.get(key)
            if pool is None:
                pool = HTTPSConnectionPool(
                    host,
                    port,
                    timeout=urllib3.Timeout(connect=C.REQUEST_TIMEOUT, read=C.REQUEST_TIMEOUT),
                    maxsize=max(C.MAX_WORKERS, C.COVER_WORKERS),
                    block=False,
                    retries=False,
                    cert_reqs="CERT_REQUIRED",
                )
                # urllib3 2.x：连接池用实例属性 ConnectionCls 构造连接，按目标 IP 绑定连接类实现钉扎
                pool.ConnectionCls = _pinned_connection_class(ip)
                self._pools[key] = pool
            return pool

    def _drop_pool(self, host: str, port: int, ip: str) -> None:
        with self._pool_lock:
            pool = self._pools.pop((host, port, ip), None)
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass

    def get(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = C.REQUEST_TIMEOUT,
        max_bytes: int = C.MAX_RESPONSE_BYTES,
        deadline: Optional[float] = None,
    ) -> HttpResponse:
        hard_deadline = self._mono() + max(0.001, float(timeout))
        if deadline is not None:
            hard_deadline = min(hard_deadline, float(deadline))
        request_headers = {"User-Agent": self.user_agent, "Accept-Encoding": "identity", "Connection": "close"}
        for name, value in (headers or {}).items():
            request_headers[str(name)] = str(value)
        current_url = str(url)
        redirects = 0

        while True:
            if self._mono() >= hard_deadline:
                raise TransientHttpError("请求超时")
            target = ssrf_policy.parse_target(current_url)
            ips = ssrf_policy.resolve_and_pin(target.host, target.port, self._resolver)
            response = None
            last_error: Optional[BaseException] = None
            for ip in ips:
                remaining = hard_deadline - self._mono()
                if remaining <= 0:
                    raise TransientHttpError("请求超时")
                pool = self._pool(target.host, target.port, ip)
                read_timeout = urllib3.Timeout(connect=min(C.REQUEST_TIMEOUT, remaining), read=remaining)
                # urllib3 2.8 的 _dns_host 也会影响自动 Host；钉扎后必须显式
                # 还原原始域名，否则 CDN 会按 IP 虚拟主机路由并返回 403。
                origin_host = _host_header(target)
                outbound_headers = dict(request_headers)
                outbound_headers["Host"] = origin_host
                try:
                    response = pool.urlopen(
                        "GET",
                        target.path,
                        headers=outbound_headers,
                        redirect=False,
                        retries=False,
                        preload_content=False,
                        decode_content=False,
                        assert_same_host=False,
                        timeout=read_timeout,
                    )
                    break
                except urllib3.exceptions.SSLError as exc:
                    self._drop_pool(target.host, target.port, ip)
                    raise HttpError("TLS 校验失败：%s" % exc) from exc
                except (urllib3.exceptions.TimeoutError, socket.timeout) as exc:
                    last_error = exc
                    self._drop_pool(target.host, target.port, ip)
                    continue
                except (urllib3.exceptions.NewConnectionError, urllib3.exceptions.NameResolutionError, OSError) as exc:
                    last_error = exc
                    self._drop_pool(target.host, target.port, ip)
                    continue
                except urllib3.exceptions.HTTPError as exc:
                    self._drop_pool(target.host, target.port, ip)
                    raise TransientHttpError("连接失败：%s" % exc) from exc
            if response is None:
                raise TransientHttpError("连接失败：%s" % (last_error or "未知错误"))
            try:
                status = int(response.status)
                resp_headers = {str(k).lower(): str(v) for k, v in response.headers.items()}
                if status in _REDIRECT_STATUSES and resp_headers.get("location"):
                    redirects += 1
                    if redirects > self.max_redirects:
                        raise PolicyError("重定向次数过多（最多 %d 次）" % self.max_redirects)
                    new_url = urljoin(current_url, resp_headers["location"].strip())
                    new_target = ssrf_policy.parse_target(new_url)
                    if (new_target.host, new_target.port) != (target.host, target.port):
                        # 跨源只保留无凭据的安全头；自定义 API Key / Cookie / Authorization 均不得外带。
                        request_headers = {
                            k: v for k, v in request_headers.items()
                            if k.lower() in _CROSS_ORIGIN_SAFE_HEADERS
                        }
                    current_url = new_url
                    continue
                if status < 200 or status >= 300:
                    raise HttpStatusError(status, current_url, resp_headers)
                chunks = []
                total = 0
                while True:
                    if self._mono() >= hard_deadline:
                        raise TransientHttpError("读取响应超时")
                    try:
                        chunk = response.read(65536, decode_content=False)
                    except (urllib3.exceptions.TimeoutError, socket.timeout, OSError) as exc:
                        self._drop_pool(target.host, target.port, ip)
                        raise TransientHttpError("读取响应失败：%s" % exc) from exc
                    except urllib3.exceptions.HTTPError as exc:
                        self._drop_pool(target.host, target.port, ip)
                        raise TransientHttpError("读取响应失败：%s" % exc) from exc
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise PolicyError("响应超过大小上限（%d 字节）" % max_bytes)
                    chunks.append(chunk)
                    if self._mono() >= hard_deadline:
                        raise TransientHttpError("读取响应超时")
                return HttpResponse(status=status, url=current_url, headers=resp_headers, body=b"".join(chunks))
            finally:
                try:
                    response.release_conn()
                except Exception:
                    pass
                try:
                    response.close()
                except Exception:
                    pass