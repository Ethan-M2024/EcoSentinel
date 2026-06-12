"""Preprocessing utilities: cloud masking, normalization, resampling."""
from __future__ import annotations

import numpy as np
import xarray as xr

# Sentinel-2 Scene Classification Layer (SCL) values
SCL_VALID = {4, 5, 6, 7}  # vegetation, bare soil, water, unclassified


def mask_clouds(ds: xr.Dataset, scl: xr.DataArray | None = None) -> xr.Dataset:
    """Apply cloud mask using SCL band or simple threshold."""
    if scl is not None:
        valid_mask = xr.zeros_like(scl, dtype=bool)
        for val in SCL_VALID:
            valid_mask = valid_mask | (scl == val)
        return ds.where(valid_mask)

    # Fallback: mask saturated pixels (reflectance > 1.0 before scaling)
    clean = {}
    for var in ds.data_vars:
        clean[var] = ds[var].where((ds[var] >= 0) & (ds[var] <= 1))
    return xr.Dataset(clean, attrs=ds.attrs)


def normalize_bands(ds: xr.Dataset) -> xr.Dataset:
    """Min-max normalize each band independently for ML feature prep."""
    normalized = {}
    for var in ds.data_vars:
        band = ds[var]
        vmin = float(band.min())
        vmax = float(band.max())
        if vmax > vmin:
            normalized[var] = (band - vmin) / (vmax - vmin)
        else:
            normalized[var] = xr.zeros_like(band)
    return xr.Dataset(normalized, attrs=ds.attrs)


def stack_to_array(ds: xr.Dataset, band_order: list[str] | None = None) -> np.ndarray:
    """Stack dataset bands into (height, width, n_bands) numpy array."""
    bands = band_order or list(ds.data_vars)
    arrays = [ds[b].values for b in bands if b in ds]
    stacked = np.stack(arrays, axis=-1)
    return stacked


def flatten_for_sklearn(ds: xr.Dataset, band_order: list[str] | None = None):
    """Flatten spatial dims → (n_pixels, n_bands). Returns (X, mask) where mask marks valid pixels."""
    cube = stack_to_array(ds, band_order)
    h, w, n = cube.shape
    flat = cube.reshape(-1, n)
    valid = ~np.any(np.isnan(flat), axis=1)
    return flat, valid, (h, w)
