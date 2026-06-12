"""Tests for Watchtower monitoring logic (network mocked)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecosentinel.config import settings


@pytest.fixture()
def watchtower(tmp_path, monkeypatch):
    """Watchtower wired to a temp database with imagery calls mocked."""
    monkeypatch.setattr(settings, "db_path", str(tmp_path / "test.duckdb"))
    from ecosentinel.database import init_schema
    from ecosentinel.monitoring import watchtower as wt
    init_schema()
    return wt


BBOX = [-105.5, 39.9, -105.2, 40.1]


def make_monitor(wt, monkeypatch, baseline=0.5, threshold=15.0):
    monkeypatch.setattr(wt, "aoi_index_mean",
                        lambda *a, **k: (baseline, "2026-05-01"))
    return wt.create_monitor(
        name="Test Forest", bbox=BBOX, geometry=None,
        index="ndvi", threshold_pct=threshold)


def test_create_monitor_captures_baseline(watchtower, monkeypatch):
    mon = make_monitor(watchtower, monkeypatch, baseline=0.42)
    assert mon["baseline_mean"] == pytest.approx(0.42)
    assert mon["status"] == "ok"
    assert mon["index_name"] == "ndvi"


def test_create_monitor_fails_without_imagery(watchtower, monkeypatch):
    monkeypatch.setattr(watchtower, "aoi_index_mean", lambda *a, **k: (None, None))
    with pytest.raises(ValueError):
        watchtower.create_monitor(name="x", bbox=BBOX, geometry=None,
                                  index="ndvi", threshold_pct=15)


def test_check_ok_when_change_small(watchtower, monkeypatch):
    mon = make_monitor(watchtower, monkeypatch, baseline=0.5, threshold=15)
    # 4% drop — under the 15% threshold
    monkeypatch.setattr(watchtower, "aoi_index_mean",
                        lambda *a, **k: (0.48, "2026-06-10"))
    result = watchtower.check_monitor(mon["id"])
    assert result["status"] == "ok"
    assert not result["alerted"]
    assert watchtower.list_alerts() == []


def test_check_alerts_on_threshold_drop(watchtower, monkeypatch):
    mon = make_monitor(watchtower, monkeypatch, baseline=0.5, threshold=15)
    # 30% drop — well past the threshold
    monkeypatch.setattr(watchtower, "aoi_index_mean",
                        lambda *a, **k: (0.35, "2026-06-10"))
    result = watchtower.check_monitor(mon["id"])
    assert result["alerted"]
    assert result["status"] == "alert"
    alerts = watchtower.list_alerts()
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "high"  # 30% falls in the 25-40 band
    assert "dropped 30.0%" in alerts[0]["message"]


def test_check_skips_already_seen_scene(watchtower, monkeypatch):
    mon = make_monitor(watchtower, monkeypatch, baseline=0.5)
    monkeypatch.setattr(watchtower, "aoi_index_mean",
                        lambda *a, **k: (0.3, "2026-06-10"))
    first = watchtower.check_monitor(mon["id"])
    assert first["alerted"]
    second = watchtower.check_monitor(mon["id"])
    assert second["status"] == "no_new_data"
    assert len(watchtower.list_alerts()) == 1  # no duplicate alert


def test_gain_does_not_alert(watchtower, monkeypatch):
    mon = make_monitor(watchtower, monkeypatch, baseline=0.5, threshold=15)
    monkeypatch.setattr(watchtower, "aoi_index_mean",
                        lambda *a, **k: (0.7, "2026-06-10"))  # +40% gain
    result = watchtower.check_monitor(mon["id"])
    assert not result["alerted"]


def test_history_records_checks(watchtower, monkeypatch):
    mon = make_monitor(watchtower, monkeypatch, baseline=0.5)
    monkeypatch.setattr(watchtower, "aoi_index_mean",
                        lambda *a, **k: (0.45, "2026-06-09"))
    watchtower.check_monitor(mon["id"])
    monkeypatch.setattr(watchtower, "aoi_index_mean",
                        lambda *a, **k: (0.44, "2026-06-11"))
    watchtower.check_monitor(mon["id"])
    history = watchtower.monitor_history(mon["id"])
    assert len(history) == 2


def test_delete_monitor(watchtower, monkeypatch):
    mon = make_monitor(watchtower, monkeypatch)
    watchtower.delete_monitor(mon["id"])
    assert watchtower.list_monitors() == []
