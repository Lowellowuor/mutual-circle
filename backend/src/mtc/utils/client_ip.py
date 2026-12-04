"""Centralized client IP extraction for reverse-proxy deployments."""

from fastapi import Request


def get_client_ip(request: Request, *, trust_proxy_headers: bool = True) -> str:
    """Return client IP for rate limiting and audit logging."""
    direct_host = (
        request.client.host if request.client and request.client.host else "unknown"
    )
    if not trust_proxy_headers:
        return direct_host

    x_real_ip = (request.headers.get("x-real-ip") or "").strip()
    if x_real_ip:
        return x_real_ip

    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first_hop = xff.split(",")[0].strip()
        if first_hop:
            return first_hop

    return direct_host
