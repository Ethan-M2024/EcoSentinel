"""Shared fixtures: isolated storage, fake scenes, synthetic rasters, mocked API client."""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import numpy as np
import pytest
import xarray as xr
import rioxarray  # noqa: F401 — registers the .rio accessor

from ecosentinel.config import settings

BOUNDS = [-105.5, 39.9, -105.2, 40.1]
RGBA = np.zeros((10, 10, 4), dtype="uint8")
RGBA[..., :3] = 128
RGBA[..., 3] = 255

BAND_DEFAULTS = {"nir": 0.5, "red": 0.1, "green": 0.12, "blue": 0.05,
                 "swir16": 0.2, "swir22": 0.15}


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Every test gets its own DuckDB file and cache directory."""
    monkeypatch.setattr(settings, "db_path", str(tmp_path / "test.duckdb"))
    monkeypatch.setattr(settings, "data_dir", str(tmp_path / "data"))
    import ecosentinel.database as db_mod
    db_mod._initialized_paths.clear()
    yield


class FakeScene:
    def __init__(self, scene_id="S2_FAKE_1", dt="2024-07-15T10:00:00+00:00",
                 cloud=5.0, bbox=BOUNDS):
        self.scene_id = scene_id
        self.datetime = datetime.fromisoformat(dt)
        self.cloud_cover = cloud
        self.bbox = list(bbox)
        self.assets = {"visual": type("A", (), {"href": "https://example.com/f.tif"})()}
        self.stac_item = type("I", (), {"properties": {}})()


@pytest.fixture
def fake_scene():
    return FakeScene()


def rio_da(value, shape=(12, 12)):
    """A small georeferenced DataArray over the Boulder test bbox."""
    y = np.linspace(40.1, 39.9, shape[0])
    x = np.linspace(-105.5, -105.3, shape[1])
    da = xr.DataArray(np.full(shape, value, dtype="float32"),
                      coords={"y": y, "x": x}, dims=["y", "x"])
    return da.rio.write_crs("EPSG:4326")


def synth_dataset(**band_values):
    arrays = {b: rio_da(v) for b, v in band_values.items()}
    ds = xr.Dataset(arrays)
    ds.attrs["scene_id"] = "S2_FAKE_1"
    ds.attrs["datetime"] = "2024-07-15T10:00:00"
    return ds


def fake_load_bands(scene, bands=None, bbox=None, resolution=10):
    bands = bands or ["nir", "red"]
    return synth_dataset(**{b: BAND_DEFAULTS[b] for b in bands})


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from ecosentinel.api.main import app
    return TestClient(app)


@pytest.fixture
def mock_imagery(monkeypatch, fake_scene):
    """Patch every network-touching call in the analysis routes."""
    import ecosentinel.api.routes.analysis as am

    calls = {"mosaic": 0, "search": 0}

    def fake_search(*a, **k):
        calls["search"] += 1
        return [fake_scene]

    def fake_mosaic(*a, **k):
        calls["mosaic"] += 1
        return RGBA.copy(), list(BOUNDS)

    monkeypatch.setattr(am, "search_scenes", fake_search)
    monkeypatch.setattr(am, "get_scene_by_id",
                        lambda sid, **k: None if sid == "missing" else fake_scene)
    monkeypatch.setattr(am, "search_scenes_window", lambda s, b, days=7, **k: [s])
    monkeypatch.setattr(am, "select_covering_tiles",
                        lambda tiles, bbox, max_tiles=10, **k: tiles)
    monkeypatch.setattr(am, "load_rgb_mosaic", fake_mosaic)
    monkeypatch.setattr(am, "load_bands", fake_load_bands)
    return calls
