"""Tests for the disk cache."""
from pathlib import Path

from ecosentinel.cache import cache_key, cache_get, cache_put
from ecosentinel.config import settings


def test_cache_key_deterministic():
    a = cache_key("preview", [1, 2, 3], {"x": 1})
    b = cache_key("preview", [1, 2, 3], {"x": 1})
    assert a == b


def test_cache_key_differs_for_different_inputs():
    assert cache_key("a", 1) != cache_key("a", 2)
    assert cache_key("a", 1) != cache_key("b", 1)


def test_cache_roundtrip():
    key = cache_key("test", 42)
    cache_put(key, {"value": "hello", "n": 7})
    assert cache_get(key) == {"value": "hello", "n": 7}


def test_cache_miss_returns_none():
    assert cache_get("nonexistent-key") is None


def test_corrupted_cache_file_returns_none():
    key = cache_key("corrupt", 1)
    cache_put(key, {"ok": True})
    p = Path(settings.data_dir) / "cache" / f"{key}.json"
    p.write_text("{not valid json")
    assert cache_get(key) is None
