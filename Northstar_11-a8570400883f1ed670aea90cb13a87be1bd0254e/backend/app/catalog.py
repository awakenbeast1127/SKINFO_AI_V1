from __future__ import annotations

import json
import os
from pathlib import Path
import threading
from typing import Any

from pydantic import BaseModel, Field

DEFAULT_CATALOG_PATH = Path(__file__).resolve().parents[2] / "shared" / "directions-catalog.json"
_MAX_CACHE_ENTRIES = 16


class ResourceProfile(BaseModel):
    requiresComputer: bool = True
    freeEntryAvailable: bool = True


class DirectionCatalogItem(BaseModel):
    id: str = Field(min_length=1)
    domainCluster: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    whyExplore: str = Field(min_length=1)
    skills: list[str] = Field(min_length=1)
    paths: list[str] = Field(min_length=1)
    experiment: str = Field(min_length=1)
    interestTags: list[str] = Field(min_length=1)
    goalTags: list[str] = Field(min_length=1)
    learningPotential: str = Field(min_length=1)
    practicalAccessibility: str = Field(min_length=1)
    resourceProfile: ResourceProfile = Field(default_factory=ResourceProfile)
    nextExplorationSteps: list[str] = Field(default_factory=list)


class CatalogLoadError(RuntimeError):
    """Raised when the shared direction catalog is missing or invalid."""


_CacheKey = tuple[str, int, int]
_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE: dict[_CacheKey, tuple[DirectionCatalogItem, ...]] = {}
_CACHE_STATS = {"hits": 0, "misses": 0}


def clear_catalog_cache() -> None:
    """Clear the validated catalog cache and reset cache statistics."""
    with _CATALOG_LOCK:
        _CATALOG_CACHE.clear()
        _CACHE_STATS["hits"] = 0
        _CACHE_STATS["misses"] = 0


def get_catalog_cache_info() -> dict[str, int]:
    """Return thread-safe snapshot of catalog cache hits, misses, and entry count."""
    with _CATALOG_LOCK:
        return {
            "hits": _CACHE_STATS["hits"],
            "misses": _CACHE_STATS["misses"],
            "entries": len(_CATALOG_CACHE),
        }


def resolve_catalog_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    env_override = os.getenv("SKINFO_CATALOG_PATH", "").strip()
    return Path(env_override) if env_override else DEFAULT_CATALOG_PATH


def _read_and_validate_catalog(resolved: Path) -> tuple[DirectionCatalogItem, ...]:
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CatalogLoadError(f"Could not parse direction catalog JSON: {exc}") from exc

    if not isinstance(raw, list) or not raw:
        raise CatalogLoadError("Direction catalog must be a non-empty JSON list.")

    items: list[DirectionCatalogItem] = []
    seen_ids: set[str] = set()
    for entry in raw:
        try:
            item = DirectionCatalogItem.model_validate(entry)
        except Exception as exc:
            raise CatalogLoadError(f"Invalid direction catalog item: {exc}") from exc
        if item.id in seen_ids:
            raise CatalogLoadError(f"Duplicate direction id in catalog: {item.id}")
        seen_ids.add(item.id)
        items.append(item)

    return tuple(items)


def load_catalog(path: str | Path | None = None) -> list[DirectionCatalogItem]:
    """Load and validate curated directions from the shared JSON catalog with mtime caching."""
    resolved = resolve_catalog_path(path)
    if not resolved.is_file():
        raise CatalogLoadError(f"Direction catalog not found at {resolved}")

    try:
        stat = resolved.stat()
        cache_key: _CacheKey = (str(resolved.resolve()), stat.st_mtime_ns, stat.st_size)
    except OSError as exc:
        raise CatalogLoadError(f"Direction catalog could not be read at {resolved}: {exc}") from exc

    with _CATALOG_LOCK:
        cached = _CATALOG_CACHE.get(cache_key)
        if cached is not None:
            _CACHE_STATS["hits"] += 1
            return [item.model_copy(deep=True) for item in cached]

    validated = _read_and_validate_catalog(resolved)

    with _CATALOG_LOCK:
        if len(_CATALOG_CACHE) >= _MAX_CACHE_ENTRIES and cache_key not in _CATALOG_CACHE:
            oldest_key = next(iter(_CATALOG_CACHE))
            _CATALOG_CACHE.pop(oldest_key, None)
        _CATALOG_CACHE[cache_key] = validated
        _CACHE_STATS["misses"] += 1

    return [item.model_copy(deep=True) for item in validated]


def load_catalog_dicts(path: str | Path | None = None) -> list[dict[str, Any]]:
    return [item.model_dump() for item in load_catalog(path)]
