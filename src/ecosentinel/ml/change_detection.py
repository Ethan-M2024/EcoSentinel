"""Vegetation and land cover change detection between two time periods."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

import numpy as np
import xarray as xr

from ..database import save_change_event
from ..processing.indices import ndvi, nbr, ndwi


@dataclass
class ChangeResult:
    index_name: str
    delta: np.ndarray
    mean_change: float
    std_change: float
    pct_significant_loss: float
    pct_significant_gain: float
    area_loss_km2: float
    area_gain_km2: float
    severity: str
    scene_id_before: str
    scene_id_after: str


SEVERITY_THRESHOLDS = {
    "critical": 0.3,
    "high": 0.2,
    "moderate": 0.1,
    "low": 0.05,
}

INDEX_FUNCS = {"ndvi": ndvi, "nbr": nbr, "ndwi": ndwi}


def detect_change(
    ds_before: xr.Dataset,
    ds_after: xr.Dataset,
    index: str = "ndvi",
    pixel_area_m2: float = 100.0,
    threshold: float = 0.1,
    aoi: dict | None = None,
) -> ChangeResult:
    """Compute pixel-level index change between two scenes."""
    if index not in INDEX_FUNCS:
        raise ValueError(f"Unsupported index '{index}'. Choose from {list(INDEX_FUNCS)}")

    fn = INDEX_FUNCS[index]
    idx_before = fn(ds_before).values.astype(float)
    idx_after = fn(ds_after).values.astype(float)

    # Align shapes by cropping to smallest common
    min_h = min(idx_before.shape[0], idx_after.shape[0])
    min_w = min(idx_before.shape[1], idx_after.shape[1])
    idx_before = idx_before[:min_h, :min_w]
    idx_after = idx_after[:min_h, :min_w]

    delta = idx_after - idx_before
    valid = ~(np.isnan(delta))
    n_valid = valid.sum()
    pixel_area_km2 = pixel_area_m2 / 1e6

    loss_mask = valid & (delta < -threshold)
    gain_mask = valid & (delta > threshold)

    mean_change = float(np.nanmean(delta))
    std_change = float(np.nanstd(delta))
    pct_loss = float(loss_mask.sum() / max(n_valid, 1) * 100)
    pct_gain = float(gain_mask.sum() / max(n_valid, 1) * 100)
    area_loss = float(loss_mask.sum() * pixel_area_km2)
    area_gain = float(gain_mask.sum() * pixel_area_km2)

    severity = _classify_severity(abs(mean_change))

    scene_before = ds_before.attrs.get("scene_id", "unknown_before")
    scene_after = ds_after.attrs.get("scene_id", "unknown_after")
    date_before = ds_before.attrs.get("datetime", "")
    date_after = ds_after.attrs.get("datetime", "")

    save_change_event(
        event_id=str(uuid.uuid4()),
        aoi=aoi or {},
        date_start=date_before,
        date_end=date_after,
        index_name=index,
        mean_change=mean_change,
        area_changed_km2=area_loss + area_gain,
        severity=severity,
    )

    return ChangeResult(
        index_name=index,
        delta=delta,
        mean_change=mean_change,
        std_change=std_change,
        pct_significant_loss=pct_loss,
        pct_significant_gain=pct_gain,
        area_loss_km2=area_loss,
        area_gain_km2=area_gain,
        severity=severity,
        scene_id_before=scene_before,
        scene_id_after=scene_after,
    )


def _classify_severity(magnitude: float) -> str:
    for label, thresh in SEVERITY_THRESHOLDS.items():
        if magnitude >= thresh:
            return label
    return "minimal"
