"""API tests: index maps, change maps, carbon, time series, GeoTIFF exports."""
import base64

import pytest

BB = {"west": -105.5, "south": 39.9, "east": -105.2, "north": 40.1}
DATES = {"date_start": "2024-06-01", "date_end": "2024-08-31"}
BEFORE_AFTER = {
    "date_before_start": "2023-06-01", "date_before_end": "2023-08-31",
    "date_after_start": "2024-06-01", "date_after_end": "2024-08-31",
}
TIFF_MAGIC = (b"II*\x00", b"MM\x00*")


# --- index map ---

@pytest.mark.parametrize("index", ["ndvi", "ndwi", "evi", "savi", "nbr", "mndwi"])
def test_index_map_all_indices(client, mock_imagery, index):
    r = client.post("/analysis/index-map",
                    json={"bbox": BB, **DATES, "index": index, "resolution": 60})
    assert r.status_code == 200
    assert r.json()["index"] == index


def test_index_map_returns_png_and_stats(client, mock_imagery):
    d = client.post("/analysis/index-map",
                    json={"bbox": BB, **DATES, "index": "ndvi"}).json()
    assert base64.b64decode(d["image_base64"])[:8] == b"\x89PNG\r\n\x1a\n"
    assert set(d["stats"]) == {"index", "mean", "std", "min", "max", "pct_positive"}


def test_index_map_ndvi_value_correct(client, mock_imagery):
    # synthetic bands: nir=0.5, red=0.1 -> NDVI = 0.4/0.6 = 0.6667
    d = client.post("/analysis/index-map",
                    json={"bbox": BB, **DATES, "index": "ndvi"}).json()
    assert abs(d["stats"]["mean"] - 0.6667) < 0.001


def test_index_map_rejects_unknown_index(client):
    r = client.post("/analysis/index-map",
                    json={"bbox": BB, **DATES, "index": "fake"})
    assert r.status_code == 422


def test_index_map_no_scenes_404(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: [])
    r = client.post("/analysis/index-map", json={"bbox": BB, **DATES, "index": "ndvi"})
    assert r.status_code == 404


def test_index_map_honors_pinned_scene(client, mock_imagery, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    from tests.conftest import FakeScene
    pinned = FakeScene(scene_id="S2_PINNED", dt="2024-06-11T10:00:00+00:00")
    monkeypatch.setattr(am, "get_scene_by_id",
                        lambda sid, **k: pinned if sid == "S2_PINNED" else None)
    d = client.post("/analysis/index-map",
                    json={"bbox": BB, **DATES, "index": "ndvi",
                          "scene_id": "S2_PINNED"}).json()
    assert d["scene_id"] == "S2_PINNED"
    assert d["date"] == "2024-06-11"


def test_index_map_with_geometry(client, mock_imagery):
    tri = {"type": "Polygon", "coordinates": [[
        [-105.45, 39.95], [-105.25, 39.95], [-105.35, 40.05], [-105.45, 39.95]]]}
    r = client.post("/analysis/index-map",
                    json={"bbox": BB, **DATES, "index": "ndvi", "geometry": tri})
    assert r.status_code == 200


def test_index_geotiff_download(client, mock_imagery):
    r = client.post("/analysis/index-map/download",
                    json={"bbox": BB, **DATES, "index": "ndvi", "resolution": 60})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/tiff"
    assert r.content[:4] in TIFF_MAGIC
    assert "ndvi" in r.headers["content-disposition"]


# --- change map ---

def test_change_map_returns_fields(client, mock_imagery):
    d = client.post("/analysis/change-map",
                    json={"bbox": BB, **BEFORE_AFTER, "index": "ndvi"}).json()
    for field in ["mean_change", "pct_loss", "pct_gain", "severity",
                  "area_loss_km2", "area_gain_km2", "date_before", "date_after"]:
        assert field in d


def test_change_map_identical_scenes_no_change(client, mock_imagery):
    d = client.post("/analysis/change-map",
                    json={"bbox": BB, **BEFORE_AFTER, "index": "ndvi"}).json()
    assert abs(d["mean_change"]) < 1e-4
    assert d["severity"] == "minimal"


def test_change_map_rejects_unsupported_index(client):
    r = client.post("/analysis/change-map",
                    json={"bbox": BB, **BEFORE_AFTER, "index": "evi"})
    assert r.status_code == 422  # change map allows ndvi/ndwi/nbr only


def test_change_map_no_scenes_404(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: [])
    r = client.post("/analysis/change-map",
                    json={"bbox": BB, **BEFORE_AFTER, "index": "ndvi"})
    assert r.status_code == 404


def test_change_geotiff_download(client, mock_imagery):
    r = client.post("/analysis/change-map/download",
                    json={"bbox": BB, **BEFORE_AFTER, "index": "ndvi"})
    assert r.status_code == 200
    assert r.content[:4] in TIFF_MAGIC


# --- legacy stats endpoints ---

def test_indices_stats_endpoint(client, mock_imagery):
    r = client.post("/analysis/indices",
                    json={"bbox": BB, **DATES, "indices": ["ndvi", "ndwi"]})
    assert r.status_code == 200
    names = {s["index"] for s in r.json()["indices"]}
    assert names == {"ndvi", "ndwi"}


def test_change_stats_endpoint(client, mock_imagery):
    r = client.post("/analysis/change",
                    json={"bbox": BB, **BEFORE_AFTER, "index": "ndvi"})
    assert r.status_code == 200
    assert "severity" in r.json()


# --- carbon ---

def test_carbon_endpoint_fields(client, mock_imagery):
    d = client.post("/analysis/carbon", json={"bbox": BB, **BEFORE_AFTER}).json()
    for field in ["total_carbon_before_Mg", "total_carbon_after_Mg",
                  "net_carbon_change_Mg", "co2_equivalent_change_Mg", "trend"]:
        assert field in d


def test_carbon_identical_scenes_zero_change(client, mock_imagery):
    d = client.post("/analysis/carbon", json={"bbox": BB, **BEFORE_AFTER}).json()
    assert abs(d["net_carbon_change_Mg"]) < 0.01


def test_carbon_no_scenes_404(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: [])
    r = client.post("/analysis/carbon", json={"bbox": BB, **BEFORE_AFTER})
    assert r.status_code == 404


# --- time series ---

def test_timeseries_one_row_per_date(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    from tests.conftest import FakeScene, fake_load_bands
    scenes = [FakeScene(scene_id=f"S2_{d}", dt=f"2024-06-{d:02d}T10:00:00+00:00")
              for d in (3, 8, 13)]
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: scenes)
    monkeypatch.setattr(am, "load_bands", fake_load_bands)
    r = client.post("/analysis/timeseries",
                    json={"bbox": BB, **DATES, "index": "ndvi"})
    assert r.status_code == 200
    assert r.json()["n_dates"] == 3


def test_timeseries_rows_sorted_and_complete(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    from tests.conftest import FakeScene, fake_load_bands
    scenes = [FakeScene(scene_id=f"S2_{d}", dt=f"2024-06-{d:02d}T10:00:00+00:00")
              for d in (13, 3, 8)]  # deliberately unsorted
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: scenes)
    monkeypatch.setattr(am, "load_bands", fake_load_bands)
    rows = client.post("/analysis/timeseries",
                       json={"bbox": BB, **DATES, "index": "ndvi"}).json()["rows"]
    dates = [r["date"] for r in rows]
    assert dates == sorted(dates)
    assert set(rows[0]) == {"date", "scene_id", "cloud_cover", "mean", "std",
                            "min", "max", "median", "n_pixels"}


def test_timeseries_no_scenes_404(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: [])
    r = client.post("/analysis/timeseries", json={"bbox": BB, **DATES, "index": "ndvi"})
    assert r.status_code == 404


def test_imagery_geotiff_download(client, mock_imagery):
    r = client.post("/analysis/download",
                    json={"scene_id": "S2_FAKE_1", "bbox": BB, "resolution": 60})
    assert r.status_code == 200
    assert r.content[:4] in TIFF_MAGIC
    assert "2024-07-15" in r.headers["content-disposition"]
