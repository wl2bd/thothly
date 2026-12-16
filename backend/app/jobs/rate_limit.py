"""A cap on how many compilations one visitor starts per hour.

Off by default: a self-hosted Thothly has one user. A public demo turns it on
with DEMO_RATE_LIMIT_PER_HOUR, so a shared link can't empty its API credits.

Kept in memory on purpose: one process serves the app, and a restart forgiving
everyone costs at most one more hour's worth.
"""

import hmac
import os
import time
from collections import deque
from ipaddress import IPv6Address, ip_address
from threading import Lock

from fastapi import HTTPException, Request, status

from app.core.config import settings

_WINDOW_S = 3600

_spent: dict[tuple[str, str], deque[float]] = {}
_lock = Lock()


def spend(request: Request, action: str) -> None:
    """Count one `action` for this visitor, or raise a 429 they can read."""
    limit = settings.demo_rate_limit_per_hour
    if limit <= 0:
        return
    now = time.monotonic()
    key = (action, _visitor(request))
    with _lock:
        for known in [k for k, times in _spent.items() if times[-1] <= now - _WINDOW_S]:
            del _spent[known]
        times = _spent.setdefault(key, deque())
        while times and times[0] <= now - _WINDOW_S:
            times.popleft()
        if len(times) < limit:
            times.append(now)
            return
        wait_s = int(times[0] + _WINDOW_S - now) + 1
    minutes = -(-wait_s // 60)
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=(
            f"This demo allows {limit} compilation{'s' if limit > 1 else ''} an hour. "
            f"Try again in {minutes} minute{'s' if minutes > 1 else ''}, or run Thothly "
            "on your own machine."
        ),
        headers={"Retry-After": str(wait_s)},
    )


def reset() -> None:
    with _lock:
        _spent.clear()


def _visitor(request: Request) -> str:
    """The visitor's address. Anyone can write a forwarding header, so one is
    believed only from our own frontend (it knows DEMO_PROXY_SECRET), and Fly's
    only on Fly, which overwrites whatever the caller sent."""
    headers, address = request.headers, None
    secret = settings.demo_proxy_secret
    sent = headers.get("x-thothly-proxy-secret", "")
    if secret and hmac.compare_digest(sent.encode(), secret.encode()):
        address = headers.get("x-thothly-visitor")
    if not address and os.environ.get("FLY_APP_NAME"):
        address = headers.get("fly-client-ip")
    return _network(address or (request.client.host if request.client else ""))


def _network(address: str) -> str:
    """An IPv6 home holds a whole /64: one visitor, however many addresses."""
    try:
        ip = ip_address(address.strip())
    except ValueError:
        return address
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return ip.exploded[:19]
    return str(ip)
