"""Spectral index computation from multi-band xarray Datasets."""
from __future__ import annotations

import numpy as np
import xarray as xr


def ndvi(ds: xr.Dataset) -> xr.DataArray:
    """Normalized Difference Vegetation Index: (NIR - Red) / (NIR + Red)."""
    nir = ds["nir"].astype("float32")
    red = ds["red"].astype("float32")
    return _safe_ratio(nir - red, nir + red, name="NDVI")


def ndwi(ds: xr.Dataset) -> xr.DataArray:
    """Normalized Difference Water Index: (Green - NIR) / (Green + NIR)."""
    green = ds["green"].astype("float32")
    nir = ds["nir"].astype("float32")
    return _safe_ratio(green - nir, green + nir, name="NDWI")


def nbr(ds: xr.Dataset) -> xr.DataArray:
    """Normalized Burn Ratio: (NIR - SWIR22) / (NIR + SWIR22)."""
    nir = ds["nir"].astype("float32")
    swir = ds["swir22"].astype("float32")
    return _safe_ratio(nir - swir, nir + swir, name="NBR")


def evi(ds: xr.Dataset) -> xr.DataArray:
    """Enhanced Vegetation Index: 2.5 * (NIR - Red) / (NIR + 6*Red - 7.5*Blue + 1)."""
    nir = ds["nir"].astype("float32")
    red = ds["red"].astype("float32")
    blue = ds["blue"].astype("float32")
    num = 2.5 * (nir - red)
    den = nir + 6.0 * red - 7.5 * blue + 1.0
    result = _safe_ratio(num, den, name="EVI")
    return result.clip(-1, 2)


def savi(ds: xr.Dataset, L: float = 0.5) -> xr.DataArray:
    """Soil Adjusted Vegetation Index."""
    nir = ds["nir"].astype("float32")
    red = ds["red"].astype("float32")
    num = (nir - red) * (1 + L)
    den = nir + red + L
    return _safe_ratio(num, den, name="SAVI")


def mndwi(ds: xr.Dataset) -> xr.DataArray:
    """Modified NDWI: (Green - SWIR16) / (Green + SWIR16)."""
    green = ds["green"].astype("float32")
    swir = ds["swir16"].astype("float32")
    return _safe_ratio(green - swir, green + swir, name="MNDWI")


def compute_all(ds: xr.Dataset) -> dict[str, xr.DataArray]:
    """Compute all available indices for a dataset."""
    indices = {}
    required = {
        "ndvi": {"nir", "red"},
        "ndwi": {"green", "nir"},
        "evi": {"nir", "red", "blue"},
        "savi": {"nir", "red"},
        "nbr": {"nir", "swir22"},
        "mndwi": {"green", "swir16"},
    }
    bands = set(ds.data_vars)
    funcs = {"ndvi": ndvi, "ndwi": ndwi, "evi": evi, "savi": savi,
              "nbr": nbr, "mndwi": mndwi}
    for name, req in required.items():
        if req.issubset(bands):
            indices[name] = funcs[name](ds)
    return indices


def _safe_ratio(num: xr.DataArray, den: xr.DataArray, name: str) -> xr.DataArray:
    result = num / den.where(den != 0)
    result = result.clip(-1, 1)
    result.name = name
    return result
