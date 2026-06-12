"""Tests for carbon stock estimation model."""
import sys
from pathlib import Path
import numpy as np
import xarray as xr
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecosentinel.ml.carbon_model import estimate_agb, estimate_carbon_stock, carbon_sequestration_delta


def make_dataset(**bands) -> xr.Dataset:
    arrays = {}
    for name, value in bands.items():
        data = np.full((10, 10), value, dtype="float32")
        arrays[name] = xr.DataArray(data, dims=["y", "x"])
    return xr.Dataset(arrays)


def test_agb_dense_forest():
    ds = make_dataset(nir=0.5, red=0.05, blue=0.03)
    agb = estimate_agb(ds)
    assert float(agb.mean()) > 80  # dense forest > 80 Mg/ha


def test_agb_bare_soil():
    ds = make_dataset(nir=0.2, red=0.18, blue=0.12)
    agb = estimate_agb(ds)
    assert float(agb.mean()) < 20  # bare soil near zero


def test_carbon_fraction():
    ds = make_dataset(nir=0.5, red=0.05, blue=0.03)
    agb = estimate_agb(ds)
    carbon = estimate_carbon_stock(ds)
    ratio = float(carbon.mean()) / float(agb.mean())
    assert abs(ratio - 0.47) < 0.01


def test_sequestration_delta_gain():
    ds_b = make_dataset(nir=0.3, red=0.1, blue=0.04)
    ds_a = make_dataset(nir=0.5, red=0.05, blue=0.03)
    result = carbon_sequestration_delta(ds_b, ds_a)
    assert result["net_carbon_change_Mg"] > 0
    assert result["trend"] == "sequestration"


def test_sequestration_delta_loss():
    ds_b = make_dataset(nir=0.5, red=0.05, blue=0.03)
    ds_a = make_dataset(nir=0.3, red=0.1, blue=0.04)
    result = carbon_sequestration_delta(ds_b, ds_a)
    assert result["net_carbon_change_Mg"] < 0
    assert result["trend"] == "emission"
