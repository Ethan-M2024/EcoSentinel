"""Tests for spectral index computation."""
import numpy as np
import pytest
import xarray as xr

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecosentinel.processing.indices import ndvi, ndwi, evi, nbr, compute_all


def make_dataset(**bands) -> xr.Dataset:
    arrays = {}
    for name, value in bands.items():
        data = np.full((10, 10), value, dtype="float32")
        arrays[name] = xr.DataArray(data, dims=["y", "x"])
    return xr.Dataset(arrays)


def test_ndvi_high_vegetation():
    ds = make_dataset(nir=0.5, red=0.1)
    result = ndvi(ds)
    expected = (0.5 - 0.1) / (0.5 + 0.1)
    assert np.allclose(result.values, expected, atol=1e-5)
    assert result.name == "NDVI"


def test_ndvi_water():
    ds = make_dataset(nir=0.02, red=0.05)
    result = ndvi(ds)
    assert float(result.mean()) < 0


def test_ndvi_clipped():
    ds = make_dataset(nir=1.0, red=0.0)
    result = ndvi(ds)
    assert float(result.max()) <= 1.0
    assert float(result.min()) >= -1.0


def test_ndwi_water():
    ds = make_dataset(green=0.15, nir=0.02)
    result = ndwi(ds)
    assert float(result.mean()) > 0  # water positive


def test_evi_vegetation():
    ds = make_dataset(nir=0.5, red=0.08, blue=0.04)
    result = evi(ds)
    assert result.name == "EVI"
    vals = result.values
    assert not np.any(np.isnan(vals))


def test_nbr_burned():
    ds = make_dataset(nir=0.1, swir22=0.5)
    result = nbr(ds)
    assert float(result.mean()) < 0  # burned = negative NBR


def test_compute_all_returns_available():
    ds = make_dataset(nir=0.4, red=0.08, green=0.1, blue=0.04)
    indices = compute_all(ds)
    assert "ndvi" in indices
    assert "ndwi" in indices
    assert "evi" in indices
    assert "nbr" not in indices  # swir22 not present


def test_safe_ratio_no_division_by_zero():
    ds = make_dataset(nir=0.0, red=0.0)
    result = ndvi(ds)
    assert not np.any(np.isinf(result.values))
