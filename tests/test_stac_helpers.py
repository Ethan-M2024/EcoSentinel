"""Tests for STAC client helpers that need no network."""
import numpy as np
import pytest

from tests.conftest import FakeScene
from ecosentinel.ingestion.stac_client import (
    select_covering_tiles, _overview_for_res, hillshade, _shape_mask,
    TNM_DATASETS, BAND_MAP,
)


def scene_at(west, south, east, north, cloud=5.0, sid="s"):
    return FakeScene(scene_id=sid, cloud=cloud, bbox=[west, south, east, north])


def test_covering_single_tile_suffices():
    big = scene_at(-106, 39, -104, 41, sid="big")
    extra = scene_at(-105.6, 39.8, -105.0, 40.2, sid="extra")
    chosen = select_covering_tiles([big, extra], [-105.5, 39.9, -105.2, 40.1])
    assert [s.scene_id for s in chosen] == ["big"]


def test_covering_needs_two_tiles():
    left = scene_at(-106, 39, -105.35, 41, sid="left")
    right = scene_at(-105.35, 39, -104, 41, sid="right")
    chosen = select_covering_tiles([left, right], [-105.5, 39.9, -105.2, 40.1])
    assert {s.scene_id for s in chosen} == {"left", "right"}


def test_covering_skips_redundant_tiles():
    a = scene_at(-106, 39, -104, 41, sid="a")
    dup = scene_at(-106, 39, -104, 41, sid="dup")
    chosen = select_covering_tiles([a, dup], [-105.5, 39.9, -105.2, 40.1])
    assert len(chosen) == 1


def test_covering_respects_max_tiles():
    tiles = [scene_at(-106 + i * 0.1, 39, -105.9 + i * 0.1, 41, sid=f"t{i}")
             for i in range(20)]
    chosen = select_covering_tiles(tiles, [-106, 39.9, -104, 40.1], max_tiles=3)
    assert len(chosen) <= 3


def test_covering_non_intersecting_returns_fallback():
    far = scene_at(10, 10, 11, 11, sid="far")
    chosen = select_covering_tiles([far], [-105.5, 39.9, -105.2, 40.1])
    assert len(chosen) == 1  # falls back to first scene rather than empty


def test_overview_levels_monotonic():
    assert _overview_for_res(10) == 0
    assert _overview_for_res(20) == 1
    assert _overview_for_res(60) == 2
    assert _overview_for_res(120) == 3


def test_hillshade_flat_terrain_uniform():
    dem = np.full((20, 20), 1000.0)
    hs = hillshade(dem)
    assert hs.shape == (20, 20)
    assert float(hs.std()) < 0.01  # flat ground shades uniformly


def test_hillshade_range_bounded():
    rng = np.random.default_rng(1)
    dem = rng.uniform(1000, 2000, (30, 30))
    hs = hillshade(dem)
    assert float(hs.min()) >= 0.0
    assert float(hs.max()) <= 1.0


def test_shape_mask_inside_outside():
    from rasterio.transform import from_bounds
    transform = from_bounds(-105.5, 39.9, -105.2, 40.1, 30, 30)
    tri = {"type": "Polygon", "coordinates": [[
        [-105.45, 39.95], [-105.25, 39.95], [-105.35, 40.05], [-105.45, 39.95]]]}
    mask = _shape_mask((30, 30), tri, transform)
    assert mask.max() == 255 and mask.min() == 0
    inside_frac = (mask == 255).mean()
    assert 0.1 < inside_frac < 0.9  # triangle is part of the box, not all of it


def test_tnm_dataset_ladder_complete():
    resolutions = sorted(res for _, res in TNM_DATASETS.values())
    assert resolutions == [1.0, 3.0, 5.0, 10.0, 30.0, 60.0]


def test_band_map_has_core_bands():
    assert {"red", "green", "blue", "nir", "swir16", "swir22"} <= set(BAND_MAP)
