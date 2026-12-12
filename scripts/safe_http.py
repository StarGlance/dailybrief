"""The only network exit for the skill: HTTPS by default, SSRF-safe, pinned DNS.

The implementation deliberately bypasses urllib's automatic redirect handling.
Every hop is validated and resolved again; the connection is made to the
validated IP while TLS SNI and certificate hostname remain the original host.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote, urljoin, urlsplit

USER_AGENT = "news-summary/6.3.0 (+https://agentskills.io)"
MAX_REDIRECTS = 3
MAX_BYTES = 8 * 1024 * 1024
DEFAULT_TIMEOUT = 12
ALLOWED_PORTS = {80, 443}
_SSL_CONTEXT = ssl.create_default_context()


class HttpError(RuntimeError):
    """Network failure; retryable marks errors a retry can plausibly fix."""

    retryable = False


class TransientHttpError(HttpError):
    """Timeout, DNS, or connection failure: safe to retry."""

    retryable = True


class PolicyError(HttpError):
    pass


class HttpStatusError(HttpError):
    """Non-2xx response with the status and headers preserved for retry policy."""

    def __init__(self, status: int, headers: Optional[Dict[str, str]] = None, url: str = ""):
        super().__init__("HTTP %d" % status)
        self.status = int(status)
        self.headers = dict(headers or {})
        self.url = url


@dataclass
class Response:
    status: int
    headers: Dict[str, str]
    body: bytes
    mime: str
    final_url: str

    @property
    def text(self) -> str:
        return decode_text(self.body)


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _ascii_host(host: str) -> str:
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise PolicyError("主机名不合法") from exc


def _parse_url(url: str, allow_http: bool = False) -> Tuple[str, str, int, str, str]:
    text = str(url or "").strip()
    if not text or len(text) > 2048 or any(ord(ch) < 32 for ch in text):
        raise PolicyError("URL 不合法")
    try:
        parsed = urlsplit(text)
    except ValueError as exc:
        raise PolicyError("URL 不合法") from exc
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise PolicyError("只允许 http/https")
    if scheme == "http" and not allow_http:
        raise PolicyError("默认只允许 HTTPS；如确需 HTTP，请显式开启安全.允许HTTP")
    if parsed.username or parsed.password:
        raise PolicyError("URL 不能带用户名/密码")
    host = parsed.hostname or ""
    if not host:
        raise PolicyError("URL 缺少主机")
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise PolicyError("端口不合法") from exc
    if port not in ALLOWED_PORTS:
        raise PolicyError("只允许 80/443 端口")
    return scheme, _ascii_host(host), port, parsed.path or "/", parsed.query or ""


def _is_public_ip(raw: str) -> bool:
    text = str(raw).split("%", 1)[0]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return bool(address.is_global) and not address.is_multicast and not address.is_reserved


def resolve_public(host: str, port: int) -> List[str]:
    """Resolve all addresses and reject the host if any is non-public."""
    try:
        infos = socket.getaddrinfo(host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise TransientHttpError("域名解析失败") from exc
    addresses: List[str] = []
    for info in infos:
        address = str(info[4][0])
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise TransientHttpError("域名没有可用地址")
    for address in addresses:
        if not _is_public_ip(address):
            raise PolicyError("目标地址不允许：只允许公网地址")
    return addresses


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._pinned_ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: float):
        super().__init__(host, port, timeout=timeout, context=_SSL_CONTEXT)
        self._pinned_ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


def _host_header(host: str, port: int, scheme: str) -> str:
    host_text = "[%s]" % host if ":" in host else host
    default = 443 if scheme == "https" else 80
    return host_text if port == default else "%s:%d" % (host_text, port)


def _remaining(deadline: Optional[float], timeout: float) -> float:
    if deadline is None:
        return timeout
    return min(timeout, deadline - time.monotonic())


def _request_once(
    url: str,
    allow_http: bool,
    headers: Optional[Dict[str, str]],
    timeout: float,
    deadline: Optional[float],
    max_bytes: int,
) -> Response:
    scheme, host, port, path, query = _parse_url(url, allow_http=allow_http)
    addresses = resolve_public(host, port)
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    if headers:
        request_headers.update({str(k): str(v) for k, v in headers.items()})
    request_headers["Host"] = _host_header(host, port, scheme)
    # Preserve pre-encoded %xx; only encode characters that cannot appear in a
    # request target.  The query string must be carried through verbatim,
    # otherwise every Bilibili/RSS endpoint loses its parameters.
    path_text = quote(path, safe="/%:@!$&'()*+,;=-._~")
    if query:
        query_text = quote(query, safe="=&%:/?@!$'()*+,;~-._")
        path_text = "%s?%s" % (path_text, query_text)
    last_error: Optional[Exception] = None
    for address in addresses:
        remaining = _remaining(deadline, timeout)
        if remaining <= 0:
            raise TransientHttpError("请求超时")
        conn: Optional[http.client.HTTPConnection] = None
        try:
            if scheme == "https":
                conn = _PinnedHTTPSConnection(host, port, address, remaining)
            else:
                conn = _PinnedHTTPConnection(host, port, address, remaining)
            conn.connect()
            conn.putrequest("GET", path_text, skip_host=True, skip_accept_encoding=True)
            for key, value in request_headers.items():
                conn.putheader(key, value)
            conn.endheaders()
            response = conn.getresponse()
            status = int(response.status)
            response_headers = {str(k).lower(): str(v) for k, v in response.getheaders()}
            mime = (response_headers.get("content-type") or "").split(";", 1)[0].strip().lower()
            if status in (301, 302, 303, 307, 308, 304):
                try:
                    response.read(1024)
                except OSError:
                    pass
                return Response(status, response_headers, b"", mime, url)
            if status < 200 or status >= 300:
                try:
                    response.read(1024)
                except OSError:
                    pass
                raise HttpStatusError(status, response_headers, url)
            chunks: List[bytes] = []
            total = 0
            while True:
                left = _remaining(deadline, timeout)
                if left <= 0:
                    raise TransientHttpError("请求超时")
                if conn.sock is not None:
                    conn.sock.settimeout(max(0.1, left))
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HttpError("响应超过 %d 字节" % max_bytes)
                chunks.append(chunk)
            return Response(status, response_headers, b"".join(chunks), mime, url)
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            last_error = exc
            continue
        finally:
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
    raise TransientHttpError("网络连接失败：%s" % (last_error or "unknown"))


def get(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = MAX_BYTES,
    deadline: Optional[float] = None,
    allow_http: bool = False,
) -> Response:
    """Fetch one URL with manual, validated redirects and a deadline."""
    current = str(url or "")
    redirects = 0
    if deadline is None:
        deadline = time.monotonic() + timeout
    while True:
        remaining = _remaining(deadline, timeout)
        if remaining <= 0:
            raise TransientHttpError("请求超时")
        response = _request_once(current, allow_http, headers, remaining, deadline, max_bytes)
        if response.status in (301, 302, 303, 307, 308):
            location = response.headers.get("location") or ""
            if not location:
                raise HttpError("重定向缺少 Location")
            redirects += 1
            if redirects > MAX_REDIRECTS:
                raise HttpError("重定向次数过多")
            current = urljoin(current, location)
            continue
        return response
