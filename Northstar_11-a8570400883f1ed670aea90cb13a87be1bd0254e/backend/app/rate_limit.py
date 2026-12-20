from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Sequence
from dataclasses import dataclass
import ipaddress
import math
import threading
import time
from typing import Callable

from fastapi import HTTPException, Request, Response

from app.config import Settings, TrustedProxyNetwork, get_settings

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
_MAX_FORWARDED_HOPS = 32


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class SlidingWindowRateLimiter:
    """In-memory per-IP sliding-window rate limiter with bounded key storage.

    Note: In-memory tracking applies to a single process/instance and is intended
    for single-instance MVP deployments. Distributed multi-instance deployments
    require a shared store such as Redis.
    """

    def __init__(
        self,
        *,
        window_seconds: float = 60.0,
        max_tracked_keys: int = 4096,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window_seconds = float(window_seconds)
        self.max_tracked_keys = max(1, int(max_tracked_keys))
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def _prune_expired_locked(self, cutoff: float) -> None:
        expired_keys: list[tuple[str, str]] = []
        for key, timestamps in self._buckets.items():
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if not timestamps:
                expired_keys.append(key)
        for key in expired_keys:
            self._buckets.pop(key, None)

    def check(self, tier: str, client_ip: str, limit: int) -> RateLimitDecision:
        safe_limit = max(1, int(limit))
        now = self._clock()
        cutoff = now - self.window_seconds
        key = (tier, client_ip)

        with self._lock:
            timestamps = self._buckets.get(key)
            if timestamps is not None:
                while timestamps and timestamps[0] <= cutoff:
                    timestamps.popleft()
                if not timestamps:
                    self._buckets.pop(key, None)
                    timestamps = None

            if timestamps is None:
                if len(self._buckets) >= self.max_tracked_keys:
                    self._prune_expired_locked(cutoff)
                while len(self._buckets) >= self.max_tracked_keys:
                    self._buckets.popitem(last=False)
                timestamps = deque()
                self._buckets[key] = timestamps
            else:
                self._buckets.move_to_end(key)

            if len(timestamps) >= safe_limit:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil((oldest + self.window_seconds) - now))
                return RateLimitDecision(
                    allowed=False,
                    limit=safe_limit,
                    remaining=0,
                    retry_after=retry_after,
                )

            timestamps.append(now)
            remaining = max(0, safe_limit - len(timestamps))
            return RateLimitDecision(
                allowed=True,
                limit=safe_limit,
                remaining=remaining,
                retry_after=0,
            )

    def tracked_key_count(self) -> int:
        with self._lock:
            return len(self._buckets)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def _parse_ip_address(raw: str | None) -> IPAddress | None:
    candidate = (raw or "").strip()
    if not candidate or len(candidate) > 64:
        return None
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def _is_trusted_proxy(
    ip_obj: IPAddress,
    trusted_proxy_networks: Sequence[TrustedProxyNetwork],
) -> bool:
    return any(ip_obj in network for network in trusted_proxy_networks)


def resolve_client_ip(
    request: Request,
    *,
    trust_proxy_headers: bool = False,
    trusted_proxy_networks: Sequence[TrustedProxyNetwork] = (),
) -> str:
    """Resolve the effective client IP for rate limiting.

    Security & deployment assumptions:
    - Forwarded headers (``X-Forwarded-For``, ``X-Real-IP``) are ignored unless
      BOTH ``trust_proxy_headers=True`` AND ``request.client.host`` belongs to
      ``trusted_proxy_networks`` (fail-closed when no trusted proxies are set).
    - ``TRUSTED_PROXY_IPS`` must list only reverse proxies/load balancers
      directly in front of this backend that append the immediate peer IP to the
      right of ``X-Forwarded-For`` (or overwrite ``X-Real-IP``).
    - ``X-Forwarded-For`` is parsed right-to-left, peeling only configured
      trusted proxy hops and returning the first untrusted IP. This prevents
      clients from spoofing the leftmost entry in a forwarded chain.
    - Any malformed forwarded value encountered before resolving an untrusted
      client IP fails closed to the socket peer IP.
    """
    peer_host = (
        str(request.client.host) if (request.client and request.client.host) else "unknown"
    )
    peer_ip = _parse_ip_address(peer_host)
    normalized_peer = str(peer_ip) if peer_ip is not None else peer_host

    if not trust_proxy_headers or not trusted_proxy_networks:
        return normalized_peer

    if peer_ip is None or not _is_trusted_proxy(peer_ip, trusted_proxy_networks):
        return normalized_peer

    xff_headers = [
        value for value in request.headers.getlist("x-forwarded-for") if value.strip()
    ]
    if xff_headers:
        raw_hops: list[str] = []
        for header_value in xff_headers:
            raw_hops.extend(header_value.split(","))

        # Walk right-to-left up to _MAX_FORWARDED_HOPS, peeling only trusted proxies.
        inspected = 0
        last_valid: IPAddress | None = None
        for hop in reversed(raw_hops):
            inspected += 1
            if inspected > _MAX_FORWARDED_HOPS:
                return normalized_peer
            hop_ip = _parse_ip_address(hop)
            if hop_ip is None:
                return normalized_peer
            last_valid = hop_ip
            if not _is_trusted_proxy(hop_ip, trusted_proxy_networks):
                return str(hop_ip)

        return str(last_valid) if last_valid is not None else normalized_peer

    real_ip_header = request.headers.get("x-real-ip")
    if real_ip_header is not None and real_ip_header.strip():
        real_ip = _parse_ip_address(real_ip_header)
        if real_ip is not None:
            return str(real_ip)
        return normalized_peer

    return normalized_peer


def make_rate_limit_dependency(
    tier: str,
    limit_getter: Callable[[Settings], int],
) -> Callable[[Request, Response], None]:
    """Create a FastAPI route dependency enforcing per-IP sliding-window limits."""

    def dependency(request: Request, response: Response) -> None:
        cfg = get_settings()
        if not cfg.rate_limit_enabled:
            return

        limiter: SlidingWindowRateLimiter | None = getattr(
            request.app.state, "rate_limiter", None
        )
        if limiter is None:
            return

        client_ip = resolve_client_ip(
            request,
            trust_proxy_headers=cfg.trust_proxy_headers,
            trusted_proxy_networks=cfg.trusted_proxy_networks,
        )
        decision = limiter.check(tier, client_ip, limit_getter(cfg))
        if not decision.allowed:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded. Please wait before trying again.",
                headers={
                    "Retry-After": str(decision.retry_after),
                    "X-RateLimit-Limit": str(decision.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )

        response.headers["X-RateLimit-Limit"] = str(decision.limit)
        response.headers["X-RateLimit-Remaining"] = str(decision.remaining)

    return dependency
