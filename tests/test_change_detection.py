"""Tests for the change detection engine."""
import numpy as np
import pytest

from tests.conftest import synth_dataset
from ecosentinel.ml.change_detection import detect_change, _classify_severity


def test_detect_change_vegetation_loss():
    before = synth_dataset(nir=0.5, red=0.05)
    after = synth_dataset(nir=0.25, red=0.12)
    r = detect_change(before, after, index="ndvi")
    assert r.mean_change < 0
    assert r.pct_significant_loss > 50


def test_detect_change_no_change():
    ds = synth_dataset(nir=0.4, red=0.1)
    r = detect_change(ds, ds, index="ndvi")
    assert abs(r.mean_change) < 1e-6
    assert r.severity == "minimal"


def test_detect_change_gain():
    before = synth_dataset(nir=0.2, red=0.15)
    after = synth_dataset(nir=0.5, red=0.05)
    r = detect_change(before, after, index="ndvi")
    assert r.mean_change > 0
    assert r.area_gain_km2 > 0


def test_detect_change_rejects_unknown_index():
    ds = synth_dataset(nir=0.4, red=0.1)
    with pytest.raises(ValueError):
        detect_change(ds, ds, index="bogus")


def test_detect_change_persists_event():
    from ecosentinel.database import query_change_events
    ds_b = synth_dataset(nir=0.5, red=0.05)
    ds_a = synth_dataset(nir=0.3, red=0.1)
    detect_change(ds_b, ds_a, index="ndvi")
    assert len(query_change_events()) == 1


def test_severity_thresholds():
    assert _classify_severity(0.35) == "critical"
    assert _classify_severity(0.22) == "high"
    assert _classify_severity(0.12) == "moderate"
    assert _classify_severity(0.06) == "low"
    assert _classify_severity(0.01) == "minimal"
