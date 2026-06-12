"""Disk cache for rendered previews and time-lapse frames.

Satellite scenes are immutable once published, so a rendered (scene, bbox,
resolution, geometry) combination never changes — cache it forever.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .config import settings


def cache_key(*parts) -> str:
    blob = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.md5(blob.encode()).hexdigest()


def _cache_dir() -> Path:
    d = Path(settings.data_dir) / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_get(key: str) -> dict | None:
    p = _cache_dir() / f"{key}.json"
    if p.exists():
        try:
            return json.loads(p.read_text())
        except Exception:
            return None
    return None


def cache_put(key: str, obj: dict):
    try:
        (_cache_dir() / f"{key}.json").write_text(json.dumps(obj))
    except Exception:
        pass  # cache failure must never break a request
