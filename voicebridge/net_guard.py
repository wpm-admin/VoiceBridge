from __future__ import annotations

import ipaddress
from urllib.parse import urlparse


class NetGuardError(PermissionError):
    """Raised when an outbound URL is blocked by local_only isolation."""


def is_local_host(host: str) -> bool:
    """Return True if host is loopback, RFC1918 private, or link-local."""
    h = (host or "").strip().strip("[]").lower()
    if not h:
        return False
    if h == "localhost" or h.endswith(".localhost") or h.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return bool(ip.is_loopback or ip.is_private or ip.is_link_local)
    except ValueError:
        return False


def is_allowed_url(url: str, *, local_only: bool = True) -> bool:
    """Check whether a URL is allowed under the current isolation policy."""
    if not local_only:
        return True
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw if "://" in raw else f"http://{raw}")
    return is_local_host(parsed.hostname or "")


def assert_url_allowed(url: str, *, local_only: bool = True) -> None:
    """Raise NetGuardError when local_only is True and the host is non-local."""
    if not is_allowed_url(url, local_only=local_only):
        parsed = urlparse(url if "://" in url else f"http://{url}")
        host = parsed.hostname or url
        raise NetGuardError(
            f"Сетевой запрос к «{host}» заблокирован режимом local_only. "
            "Отключите local_only в настройках, если нужен внешний сервер."
        )
