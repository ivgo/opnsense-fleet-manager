"""HTTP helpers shared by the API, middleware and audit code."""

from __future__ import annotations

from starlette.requests import Request

from app.core.config import settings


def resolve_client_ip(request: Request) -> str:
    """Return the caller address, honouring proxies only when they are trusted.

    ``TRUSTED_PROXY_IPS`` accepts exact addresses, CIDR blocks or ``*``. Behind a
    proxy, ``X-Real-IP`` (which the bundled nginx overwrites) is preferred over
    ``X-Forwarded-For`` because the latter is appended to, and therefore
    spoofable, unless the proxy sanitises it.
    """
    peer = request.client.host if request.client and request.client.host else ""
    if peer and _is_trusted_proxy(peer):
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            return real_ip.strip()
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return peer or "unknown"


def _is_trusted_proxy(peer: str) -> bool:
    import ipaddress

    for entry in settings.trusted_proxy_ips:
        if entry == "*":
            return True
        try:
            if ipaddress.ip_address(peer) in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


__all__ = ["resolve_client_ip"]
