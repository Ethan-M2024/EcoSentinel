"""Tests for preprocessing: cloud masking, normalization, array reshaping."""
import numpy as np
import xarray as xr

from ecosentinel.processing.preprocess import (
    mask_clouds, normalize_bands, stack_to_array, flatten_for_sklearn, SCL_VALID,
)


def make_ds(**bands):
    arrays = {k: xr.DataArray(np.full((8, 8), v, dtype="float32"), dims=["y", "x"])
              for k, v in bands.items()}
    return xr.Dataset(arrays)


def test_mask_clouds_with_scl_keeps_valid_classes():
    ds = make_ds(red=0.2)
    scl = xr.DataArray(np.full((8, 8), 4), dims=["y", "x"])  # vegetation class
    out = mask_clouds(ds, scl)
    assert not np.any(np.isnan(out["red"].values))


def test_mask_clouds_with_scl_removes_cloud_classes():
    ds = make_ds(red=0.2)
    scl = xr.DataArray(np.full((8, 8), 9), dims=["y", "x"])  # cloud high prob
    out = mask_clouds(ds, scl)
    assert np.all(np.isnan(out["red"].values))


def test_mask_clouds_fallback_clamps_out_of_range():
    ds = make_ds(red=1.5)  # impossible reflectance
    out = mask_clouds(ds)
    assert np.all(np.isnan(out["red"].values))


def test_mask_clouds_fallback_keeps_valid():
    ds = make_ds(red=0.3)
    out = mask_clouds(ds)
    assert not np.any(np.isnan(out["red"].values))


def test_scl_valid_classes_are_ground():
    assert 4 in SCL_VALID and 5 in SCL_VALID and 6 in SCL_VALID


def test_normalize_bands_zero_to_one():
    ds = make_ds(red=0.3)
    ds["red"][0, 0] = 0.1
    ds["red"][7, 7] = 0.9
    out = normalize_bands(ds)
    assert float(out["red"].min()) == 0.0
    assert float(out["red"].max()) == 1.0


def test_normalize_constant_band_is_zero():
    ds = make_ds(red=0.5)
    out = normalize_bands(ds)
    assert float(out["red"].max()) == 0.0


def test_stack_to_array_shape():
    ds = make_ds(red=0.1, nir=0.5, green=0.2)
    cube = stack_to_array(ds, ["red", "nir", "green"])
    assert cube.shape == (8, 8, 3)


def test_flatten_for_sklearn_shapes_and_mask():
    ds = make_ds(red=0.1, nir=0.5)
    ds["red"][0, 0] = np.nan
    flat, valid, (h, w) = flatten_for_sklearn(ds, ["red", "nir"])
    assert flat.shape == (64, 2)
    assert (h, w) == (8, 8)
    assert valid.sum() == 63  # one NaN pixel excluded
