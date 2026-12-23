"""URL 与目标地址策略（HTTPS-only、端口白名单、公网地址校验、DNS 解析）。

与传输层解耦，便于单测；所有网络请求必须经过这里的校验。
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple
from urllib.parse import quote, urlsplit, urlunsplit

from ports.http import PolicyError
from shared import constants as C


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int
    path: str
    url: str


def _idna(host: str) -> str:
    text = str(host or "").strip().lower().rstrip(".")
    if not text:
        return ""
    try:
        return text.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return ""


def parse_target(url: str) -> Target:
    raw = str(url or "").strip()
    if not raw:
        raise PolicyError("URL 为空")
    if len(raw) > C.MAX_URL_LENGTH:
        raise PolicyError("URL 超过长度上限")
    if any(ord(ch) < 32 or ch == " " for ch in raw):
        raise PolicyError("URL 含非法字符")
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise PolicyError("URL 无法解析") from exc
    scheme = (parts.scheme or "").lower()
    if scheme != "https":
        raise PolicyError("只允许 HTTPS 请求（当前 %r）" % (scheme or "无协议"))
    if parts.username is not None or parts.password is not None:
        raise PolicyError("URL 不允许携带用户名或密码")
    host_raw = parts.hostname
    if not host_raw:
        raise PolicyError("URL 缺少主机名")
    try:
        port = parts.port if parts.port is not None else 443
    except ValueError as exc:
        raise PolicyError("URL 端口不合法") from exc
    if port not in C.ALLOWED_PORTS:
        raise PolicyError("仅 HTTPS/443 端口（当前 %d）" % port)
    host = _idna(host_raw)
    if not host:
        raise PolicyError("主机名不合法")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
        if host.startswith("[") or host.endswith("]"):
            raise PolicyError("主机名不合法")
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="=&%:@!$'()*+,;/?-._~")
    # URL 与 HTTP Host 的 IPv6 字面量都必须保留 []；DNS/SNI 仍使用裸 host。
    host_for_netloc = "[%s]" % host if ip is not None and ip.version == 6 else host
    netloc = host_for_netloc if port == 443 else "%s:%d" % (host_for_netloc, port)
    normalized = urlunsplit(("https", netloc, path, query, ""))
    return Target(scheme="https", host=host, port=port, path=path + ("?" + query if query else ""), url=normalized)


def is_public_ip(value: str) -> bool:
    try:
        addr = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    ):
        return False
    return True


def _normalize_ips(records: Iterable) -> List[str]:
    ips: List[str] = []
    for record in records:
        candidates: List[object] = []
        if isinstance(record, str):
            candidates = [record]
        elif isinstance(record, (tuple, list)):
            candidates = list(record)
            if len(record) >= 5 and isinstance(record[4], (tuple, list)) and record[4]:
                candidates = [record[4][0]]
            elif len(record) == 2 and isinstance(record[1], (tuple, list)) and record[1]:
                candidates = [record[1][0]]
        for part in candidates:
            if not isinstance(part, str):
                continue
            try:
                ipaddress.ip_address(part)
            except ValueError:
                continue
            if part not in ips:
                ips.append(part)
    return ips


def resolve_and_pin(host: str, port: int, resolver: Optional[object] = None) -> List[str]:
    """解析主机全部地址并校验都是公网地址；任一非公网即拒绝（防混合 DNS）。"""
    ips: List[str] = []
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        try:
            if resolver is not None:
                records = resolver(host, port)
            else:
                records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (socket.gaierror, OSError) as exc:
            from ports.http import TransientHttpError

            raise TransientHttpError("域名解析失败：%s" % host) from exc
        ips = _normalize_ips(records or [])
    if not ips:
        from ports.http import TransientHttpError

        raise TransientHttpError("域名没有可用地址：%s" % host)
    for ip in ips:
        if not is_public_ip(ip):
            raise PolicyError("目标地址不是公网地址：%s" % ip)
    return ips


def origin_of(url: str) -> Tuple[str, int]:
    try:
        target = parse_target(url)
    except PolicyError:
        return ("", 0)
    return (target.host, target.port)