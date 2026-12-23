"""Disk cache for database responses, plus the offline demo fixtures.

`HEPVAR_DEMO_MODE=1` answers from `evidence/fixtures/<variant>/<source>.json` first.
`HEPVAR_PERSIST_FIXTURES=1` writes new fixtures. It is off by default on purpose: the
fixtures folder is under version control, so writing to it for every analysis would put
patients' variants into git.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Awaitable, Callable

import diskcache

from backend.config import get_settings

# Raise this when the shape or the meaning of cached payloads changes.
CACHE_VERSION = 2

_cache: diskcache.Cache | None = None


def _get_cache() -> diskcache.Cache:
    global _cache
    if _cache is None:
        s = get_settings()
        Path(s.cache_dir).mkdir(parents=True, exist_ok=True)
        _cache = diskcache.Cache(s.cache_dir)
    return _cache


def variant_key(chrom: str, pos: int, ref: str, alt: str, assembly: str = "GRCh38") -> str:
    return f"{assembly}_{chrom}_{pos}_{ref}_{alt}"


def fixture_path(variant_key_str: str, source: str) -> Path:
    return Path(get_settings().fixtures_dir) / variant_key_str / f"{source}.json"


def load_fixture(variant_key_str: str, source: str) -> Any | None:
    p = fixture_path(variant_key_str, source)
    if not p.exists():
        return None
    return json.loads(p.read_text())


def save_fixture(variant_key_str: str, source: str, data: Any) -> None:
    p = fixture_path(variant_key_str, source)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, default=str))


async def cached_fetch(
    *,
    variant_key_str: str,
    source: str,
    fetcher: Callable[[], Awaitable[Any]],
    ttl_seconds: int = 60 * 60 * 24 * 7,
) -> Any:
    """Fixture (demo mode only), then cache, then network.

    A fetcher must raise when the source cannot be reached. An empty answer is returned
    but never cached, so one bad minute at a database cannot look like "no record" for a week.
    """
    s = get_settings()
    if s.demo_mode:
        fix = load_fixture(variant_key_str, source)
        if fix is not None:
            return fix

    cache_key = f"v{CACHE_VERSION}::{variant_key_str}::{source}"
    c = _get_cache()
    hit = c.get(cache_key)
    if hit is not None:
        return hit

    data = await fetcher()
    if not data or (isinstance(data, dict) and "error" in data):
        return data
    c.set(cache_key, data, expire=ttl_seconds)
    if s.persist_fixtures:
        save_fixture(variant_key_str, source, data)
    return data
