from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import logging
import os
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

TrustedProxyNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

APP_VERSION = "0.2.0"

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
)
DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"
DEFAULT_RESEARCH_BASE_URL = "https://api.tavily.com"
DEFAULT_MAX_REQUEST_BODY_BYTES = 131072
_LOCAL_HTTP_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_ALLOWED_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
_ALLOWED_LOG_FORMATS = frozenset({"text", "json"})


def _parse_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(name: str, default: int, *, min_value: int, max_value: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        logger.warning("Invalid integer for %s; falling back to default %d.", name, default)
        return default
    if value < min_value or value > max_value:
        clamped = max(min_value, min(max_value, value))
        logger.warning(
            "Out-of-range value for %s; clamped to %d (allowed %d..%d).",
            name,
            clamped,
            min_value,
            max_value,
        )
        return clamped
    return value


def _parse_float(name: str, default: float, *, min_value: float, max_value: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        logger.warning("Invalid float for %s; falling back to default %.1f.", name, default)
        return default
    if value < min_value or value > max_value:
        clamped = max(min_value, min(max_value, value))
        logger.warning(
            "Out-of-range value for %s; clamped to %.1f (allowed %.1f..%.1f).",
            name,
            clamped,
            min_value,
            max_value,
        )
        return clamped
    return value


def validate_service_base_url(raw: str | None, *, default: str, env_name: str) -> str:
    """Allow https:// URLs or local http:// loopback URLs; fall back safely otherwise."""
    candidate = (raw or "").strip().rstrip("/")
    if not candidate:
        return default

    parsed = urlparse(candidate)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()

    if scheme == "https" and host:
        return candidate
    if scheme == "http" and host in _LOCAL_HTTP_HOSTS:
        return candidate

    logger.warning(
        "Unsafe or invalid base URL configured for %s; falling back to default.",
        env_name,
    )
    return default


def parse_cors_origins(raw: str | None, *, allow_credentials: bool = False) -> tuple[str, ...]:
    """Parse comma-separated CORS origins, normalizing trailing slashes safely."""
    if raw is None or not raw.strip():
        return DEFAULT_CORS_ORIGINS

    origins: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        origin = part.strip().rstrip("/")
        if not origin:
            continue
        if origin == "*":
            if allow_credentials:
                logger.warning("Ignoring wildcard CORS origin '*' because credentials are enabled.")
                continue
        else:
            parsed = urlparse(origin)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                logger.warning("Ignoring malformed CORS origin entry.")
                continue
            origin = f"{parsed.scheme.lower()}://{parsed.netloc}"

        if origin not in seen:
            seen.add(origin)
            origins.append(origin)

    return tuple(origins) if origins else DEFAULT_CORS_ORIGINS


def parse_trusted_proxy_networks(raw: str | None) -> tuple[TrustedProxyNetwork, ...]:
    """Parse comma-separated trusted reverse-proxy IP addresses or CIDRs (fail-closed empty default)."""
    if raw is None or not raw.strip():
        return ()

    networks: list[TrustedProxyNetwork] = []
    seen: set[str] = set()
    for part in raw.split(","):
        candidate = part.strip()
        if not candidate:
            continue
        try:
            network = ipaddress.ip_network(candidate, strict=False)
        except ValueError:
            logger.warning("Ignoring malformed TRUSTED_PROXY_IPS entry.")
            continue
        key = str(network)
        if key not in seen:
            seen.add(key)
            networks.append(network)

    return tuple(networks)


@dataclass(frozen=True)
class Settings:
    llm_enabled: bool
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_timeout: float
    research_enabled: bool
    research_provider: str
    research_api_key: str
    research_base_url: str
    research_timeout: float
    cors_allow_origins: tuple[str, ...]
    cors_allow_credentials: bool = False
    rate_limit_enabled: bool = True
    rate_limit_research_per_min: int = 10
    rate_limit_recommendations_per_min: int = 30
    rate_limit_discovery_per_min: int = 60
    rate_limit_evaluate_per_min: int = 60
    trust_proxy_headers: bool = False
    trusted_proxy_networks: tuple[TrustedProxyNetwork, ...] = ()
    max_request_body_bytes: int = DEFAULT_MAX_REQUEST_BODY_BYTES
    log_level: str = "INFO"
    log_format: str = "text"

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_enabled and self.llm_api_key and self.llm_model)

    @property
    def research_configured(self) -> bool:
        return bool(
            self.research_enabled
            and self.research_provider == "tavily"
            and self.research_api_key
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "llm_enabled": self.llm_enabled,
            "llm_api_key": self.llm_api_key,
            "llm_base_url": self.llm_base_url,
            "llm_model": self.llm_model,
            "llm_timeout": self.llm_timeout,
            "research_enabled": self.research_enabled,
            "research_provider": self.research_provider,
            "research_api_key": self.research_api_key,
            "research_base_url": self.research_base_url,
            "research_timeout": self.research_timeout,
            "cors_allow_origins": list(self.cors_allow_origins),
            "cors_allow_credentials": self.cors_allow_credentials,
            "rate_limit_enabled": self.rate_limit_enabled,
            "rate_limit_research_per_min": self.rate_limit_research_per_min,
            "rate_limit_recommendations_per_min": self.rate_limit_recommendations_per_min,
            "rate_limit_discovery_per_min": self.rate_limit_discovery_per_min,
            "rate_limit_evaluate_per_min": self.rate_limit_evaluate_per_min,
            "trust_proxy_headers": self.trust_proxy_headers,
            "trusted_proxy_ips": [str(net) for net in self.trusted_proxy_networks],
            "max_request_body_bytes": self.max_request_body_bytes,
            "log_level": self.log_level,
            "log_format": self.log_format,
        }


def get_settings() -> Settings:
    """Read and validate current environment settings without caching stale test overrides."""
    cors_allow_credentials = False
    cors_origins = parse_cors_origins(
        os.getenv("CORS_ALLOW_ORIGINS"),
        allow_credentials=cors_allow_credentials,
    )
    raw_log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    log_level = raw_log_level if raw_log_level in _ALLOWED_LOG_LEVELS else "INFO"

    raw_log_format = os.getenv("LOG_FORMAT", "text").strip().lower()
    log_format = raw_log_format if raw_log_format in _ALLOWED_LOG_FORMATS else "text"

    return Settings(
        llm_enabled=_parse_bool("LLM_ENABLED", False),
        llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
        llm_base_url=validate_service_base_url(
            os.getenv("LLM_BASE_URL"),
            default=DEFAULT_LLM_BASE_URL,
            env_name="LLM_BASE_URL",
        ),
        llm_model=os.getenv("LLM_MODEL", "").strip(),
        llm_timeout=_parse_float(
            "LLM_TIMEOUT_SECONDS", 30.0, min_value=1.0, max_value=120.0
        ),
        research_enabled=_parse_bool("RESEARCH_ENABLED", False),
        research_provider=os.getenv("RESEARCH_PROVIDER", "tavily").strip().lower(),
        research_api_key=os.getenv("RESEARCH_API_KEY", "").strip(),
        research_base_url=validate_service_base_url(
            os.getenv("RESEARCH_BASE_URL"),
            default=DEFAULT_RESEARCH_BASE_URL,
            env_name="RESEARCH_BASE_URL",
        ),
        research_timeout=_parse_float(
            "RESEARCH_TIMEOUT_SECONDS", 25.0, min_value=1.0, max_value=120.0
        ),
        cors_allow_origins=cors_origins,
        cors_allow_credentials=cors_allow_credentials,
        rate_limit_enabled=_parse_bool("RATE_LIMIT_ENABLED", True),
        rate_limit_research_per_min=_parse_int(
            "RATE_LIMIT_RESEARCH_PER_MIN", 10, min_value=1, max_value=10000
        ),
        rate_limit_recommendations_per_min=_parse_int(
            "RATE_LIMIT_RECOMMENDATIONS_PER_MIN", 30, min_value=1, max_value=10000
        ),
        rate_limit_discovery_per_min=_parse_int(
            "RATE_LIMIT_DISCOVERY_PER_MIN", 60, min_value=1, max_value=10000
        ),
        rate_limit_evaluate_per_min=_parse_int(
            "RATE_LIMIT_EVALUATE_PER_MIN", 60, min_value=1, max_value=10000
        ),
        trust_proxy_headers=_parse_bool("TRUST_PROXY_HEADERS", False),
        trusted_proxy_networks=parse_trusted_proxy_networks(
            os.getenv("TRUSTED_PROXY_IPS")
        ),
        max_request_body_bytes=_parse_int(
            "MAX_REQUEST_BODY_BYTES",
            DEFAULT_MAX_REQUEST_BODY_BYTES,
            min_value=1024,
            max_value=10485760,
        ),
        log_level=log_level,
        log_format=log_format,
    )
