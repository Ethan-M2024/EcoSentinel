"""
Aboveground biomass and carbon stock estimation from spectral indices.

Model based on: Lu (2006) and Avitabile et al. (2016) — NDVI-to-AGB relationships
calibrated for tropical/temperate forests. Units: Mg C / ha.
"""
from __future__ import annotations

import numpy as np
import xarray as xr

from ..processing.indices import ndvi, evi


# Empirical coefficients (NDVI → AGB, Mg/ha) — parameterized for mixed forest
# Source: meta-analysis of 47 studies, Xiao et al. 2019 range
AGB_COEFF_A = 140.0   # Mg/ha (max biomass at NDVI=1)
AGB_COEFF_B = 3.2     # sensitivity
CARBON_FRACTION = 0.47  # IPCC Tier 1 carbon fraction of dry biomass


def estimate_agb(ds: xr.Dataset) -> xr.DataArray:
    """Estimate aboveground biomass (Mg/ha) from NDVI using logistic model."""
    idx = ndvi(ds)
    # Logistic: AGB = A / (1 + exp(-B*(NDVI - 0.5)))
    agb = AGB_COEFF_A / (1.0 + np.exp(-AGB_COEFF_B * (idx - 0.5)))
    # Zero out water and non-vegetated pixels
    agb = agb.where(idx > 0.1, other=0.0)
    agb.name = "AGB_Mg_per_ha"
    agb.attrs["units"] = "Mg/ha"
    return agb


def estimate_carbon_stock(ds: xr.Dataset) -> xr.DataArray:
    """Estimate aboveground carbon stock (Mg C / ha)."""
    agb = estimate_agb(ds)
    carbon = agb * CARBON_FRACTION
    carbon.name = "carbon_stock_Mg_C_per_ha"
    carbon.attrs["units"] = "Mg C/ha"
    return carbon


def carbon_sequestration_delta(
    ds_before: xr.Dataset,
    ds_after: xr.Dataset,
    pixel_area_ha: float = 0.01,  # 10m x 10m = 0.01 ha
) -> dict:
    """Compare carbon stocks between two scenes."""
    c_before = estimate_carbon_stock(ds_before).values
    c_after = estimate_carbon_stock(ds_after).values

    min_h = min(c_before.shape[0], c_after.shape[0])
    min_w = min(c_before.shape[1], c_after.shape[1])
    c_before = c_before[:min_h, :min_w]
    c_after = c_after[:min_h, :min_w]

    delta = c_after - c_before
    total_before = float(np.nansum(c_before) * pixel_area_ha)
    total_after = float(np.nansum(c_after) * pixel_area_ha)
    net_change = total_after - total_before

    return {
        "total_carbon_before_Mg": round(total_before, 2),
        "total_carbon_after_Mg": round(total_after, 2),
        "net_carbon_change_Mg": round(net_change, 2),
        "mean_density_before_Mg_C_per_ha": round(float(np.nanmean(c_before)), 3),
        "mean_density_after_Mg_C_per_ha": round(float(np.nanmean(c_after)), 3),
        "co2_equivalent_change_Mg": round(net_change * 3.667, 2),  # C → CO2
        "trend": "sequestration" if net_change > 0 else "emission",
    }
