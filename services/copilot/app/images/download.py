from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import httpx

from app.core.exceptions import AppError

_MAX_REDIRECTS = 3
_ALLOWED_HOST_SUFFIXES = (
    ".aliyuncs.com",
    ".aliyun.com",
    ".dashscope.com",
)
_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


def assert_safe_image_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise AppError("只允许通过 HTTPS 下载生成结果", code=40074, status_code=400)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or parsed.username or parsed.password or parsed.port not in {None, 443}:
        raise AppError("生成结果地址不安全", code=40074, status_code=400)
    if any(char.isdigit() for char in host) and _is_ip(host):
        raise AppError("拒绝直接通过 IP 下载生成结果", code=40074, status_code=400)
    if not any(host == suffix[1:] or host.endswith(suffix) for suffix in _ALLOWED_HOST_SUFFIXES):
        raise AppError("生成结果域名不在允许名单", code=40074, status_code=400)
    _assert_public_host(host)
    return url


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _assert_public_host(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise AppError("无法解析生成结果域名", code=40074, status_code=400) from exc
    for info in infos:
        raw = info[4][0]
        address = ipaddress.ip_address(raw)
        if address.is_private or address.is_loopback or address.is_link_local or address.is_multicast:
            raise AppError("拒绝下载内网地址", code=40074, status_code=400)
        for network in _BLOCKED_NETWORKS:
            if address in network:
                raise AppError("拒绝下载内网地址", code=40074, status_code=400)


async def download_generated_image(
    url: str,
    *,
    max_bytes: int,
    timeout: float = 30.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    current = assert_safe_image_url(url)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout, connect=min(8.0, timeout)),
        transport=transport,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            try:
                response = await client.get(current)
            except httpx.HTTPError as exc:
                raise AppError("下载生成图片失败", code=50271, status_code=502) from exc
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if not location:
                    raise AppError("生成图片重定向无效", code=50271, status_code=502)
                current = assert_safe_image_url(str(httpx.URL(current).join(location)))
                continue
            if response.status_code >= 400:
                raise AppError("下载生成图片被拒绝", code=50271, status_code=502)
            data = response.content
            if len(data) > max_bytes:
                raise AppError("生成图片超过下载上限", code=40075, status_code=400)
            if not data:
                raise AppError("生成图片为空", code=50271, status_code=502)
            return data
    raise AppError("生成图片重定向次数过多", code=40074, status_code=400)
