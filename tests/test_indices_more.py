"""Additional spectral index coverage."""
import numpy as np
import xarray as xr

from ecosentinel.processing.indices import savi, mndwi, evi, ndvi, compute_all


def make_dataset(**bands) -> xr.Dataset:
    return xr.Dataset({n: xr.DataArray(np.full((10, 10), v, dtype="float32"),
                                       dims=["y", "x"]) for n, v in bands.items()})


def test_savi_less_than_ndvi_for_sparse_cover():
    ds = make_dataset(nir=0.25, red=0.12)
    assert float(savi(ds).mean()) < float(ndvi(ds).mean())


def test_savi_name():
    ds = make_dataset(nir=0.4, red=0.1)
    assert savi(ds).name == "SAVI"


def test_mndwi_water_positive():
    ds = make_dataset(green=0.12, swir16=0.02)
    assert float(mndwi(ds).mean()) > 0


def test_mndwi_land_negative():
    ds = make_dataset(green=0.10, swir16=0.25)
    assert float(mndwi(ds).mean()) < 0


def test_evi_higher_for_dense_canopy():
    sparse = make_dataset(nir=0.25, red=0.1, blue=0.05)
    dense = make_dataset(nir=0.55, red=0.04, blue=0.03)
    assert float(evi(dense).mean()) > float(evi(sparse).mean())


def test_compute_all_full_band_set():
    ds = make_dataset(nir=0.4, red=0.08, green=0.1, blue=0.04,
                      swir16=0.2, swir22=0.12)
    out = compute_all(ds)
    assert set(out) == {"ndvi", "ndwi", "evi", "savi", "nbr", "mndwi"}


def test_compute_all_empty_for_no_bands():
    ds = make_dataset(swir16=0.2)
    assert compute_all(ds) == {}
