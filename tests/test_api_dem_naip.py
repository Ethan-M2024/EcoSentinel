"""API tests: DEM, elevation point queries, NAIP."""
import base64

import numpy as np
import pytest

from tests.conftest import rio_da, RGBA, BOUNDS

BB = {"west": -105.5, "south": 39.9, "east": -105.2, "north": 40.1}
TIFF_MAGIC = (b"II*\x00", b"MM\x00*")


@pytest.fixture
def mock_dem(monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "load_dem",
                        lambda bbox, geometry=None, source="glo30", **k: rio_da(1500.0))


# --- DEM map ---

def test_dem_elevation_map(client, mock_dem):
    r = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "elevation", "source": "glo30"})
    assert r.status_code == 200
    d = r.json()
    assert d["elevation_mean_m"] == 1500.0
    assert base64.b64decode(d["image_base64"])[:8] == b"\x89PNG\r\n\x1a\n"


def test_dem_hillshade_map(client, mock_dem):
    r = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "hillshade", "source": "usgs1m"})
    assert r.status_code == 200
    assert r.json()["style"] == "hillshade"


@pytest.mark.parametrize("source", ["glo30", "3dep", "usgs1m", "usgs3m",
                                    "usgs5m", "usgs10m", "usgs30m", "usgs60m"])
def test_dem_accepts_all_sources(client, mock_dem, source):
    r = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "elevation", "source": source})
    assert r.status_code == 200


def test_dem_source_label_in_response(client, mock_dem):
    d = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "elevation", "source": "usgs1m"}).json()
    assert "USGS 3DEP 1 m" in d["source"]


def test_dem_rejects_bad_style(client):
    r = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "rainbow", "source": "glo30"})
    assert r.status_code == 422


def test_dem_rejects_bad_source(client):
    r = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "elevation", "source": "nasa"})
    assert r.status_code == 422


def test_dem_no_coverage_404(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "load_dem",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("no tiles")))
    r = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "elevation", "source": "usgs1m"})
    assert r.status_code == 404


def test_dem_geotiff_download(client, mock_dem):
    r = client.post("/analysis/dem/download",
                    json={"bbox": BB, "style": "elevation", "source": "glo30"})
    assert r.status_code == 200
    assert r.content[:4] in TIFF_MAGIC


def test_dem_stats_consistent(client, mock_dem):
    d = client.post("/analysis/dem",
                    json={"bbox": BB, "style": "elevation", "source": "glo30"}).json()
    assert d["elevation_min_m"] <= d["elevation_mean_m"] <= d["elevation_max_m"]


# --- elevation point ---

@pytest.fixture
def mock_sample(monkeypatch):
    import ecosentinel.ingestion.stac_client as sc
    monkeypatch.setattr(sc, "sample_elevation",
                        lambda lon, lat, source="usgs1m": 1000.0)


def test_elevation_point_meters_and_feet(client, mock_sample):
    d = client.post("/analysis/elevation-point",
                    json={"lat": 40.0, "lon": -105.3, "source": "usgs1m"}).json()
    assert d["elevation_m"] == 1000.0
    assert abs(d["elevation_ft"] - 3280.8) < 0.1


def test_elevation_point_echoes_coordinates(client, mock_sample):
    d = client.post("/analysis/elevation-point",
                    json={"lat": 40.0, "lon": -105.3, "source": "glo30"}).json()
    assert d["lat"] == 40.0 and d["lon"] == -105.3


def test_elevation_point_rejects_bad_lat(client):
    r = client.post("/analysis/elevation-point",
                    json={"lat": 91.0, "lon": 0.0, "source": "glo30"})
    assert r.status_code == 422


def test_elevation_point_rejects_bad_lon(client):
    r = client.post("/analysis/elevation-point",
                    json={"lat": 0.0, "lon": -181.0, "source": "glo30"})
    assert r.status_code == 422


def test_elevation_point_no_data_404(client, monkeypatch):
    import ecosentinel.ingestion.stac_client as sc
    monkeypatch.setattr(sc, "sample_elevation", lambda lon, lat, source="x": None)
    r = client.post("/analysis/elevation-point",
                    json={"lat": 0.0, "lon": 0.0, "source": "glo30"})
    assert r.status_code == 404


def test_elevation_point_falls_back_to_global(client, monkeypatch):
    import ecosentinel.ingestion.stac_client as sc

    def selective(lon, lat, source="usgs1m"):
        return 500.0 if source == "glo30" else None

    monkeypatch.setattr(sc, "sample_elevation", selective)
    d = client.post("/analysis/elevation-point",
                    json={"lat": 45.0, "lon": 6.0, "source": "usgs1m"}).json()
    assert d["elevation_m"] == 500.0
    assert "fallback" in d["source"]


def test_elevation_point_negative_elevations_allowed(client, monkeypatch):
    import ecosentinel.ingestion.stac_client as sc
    monkeypatch.setattr(sc, "sample_elevation", lambda lon, lat, source="x": -86.0)
    d = client.post("/analysis/elevation-point",
                    json={"lat": 36.23, "lon": -116.77, "source": "usgs1m"}).json()
    assert d["elevation_m"] == -86.0
    assert d["elevation_ft"] < 0


# --- NAIP ---

@pytest.fixture
def mock_naip(monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "load_naip_preview",
                        lambda bbox, geometry=None, **k: (RGBA.copy(), list(BOUNDS),
                                                          "2023-09-25"))


def test_naip_preview(client, mock_naip):
    small = {"west": -105.30, "south": 39.99, "east": -105.26, "north": 40.02}
    r = client.post("/analysis/naip-preview",
                    json={"scene_id": "x", "bbox": small, "resolution": 10})
    assert r.status_code == 200
    d = r.json()
    assert d["capture_date"] == "2023-09-25"
    assert "NAIP" in d["source"]


def test_naip_rejects_oversized_area(client, mock_naip):
    r = client.post("/analysis/naip-preview",
                    json={"scene_id": "x", "bbox": BB, "resolution": 10})
    assert r.status_code == 422  # whole-county view too big for 1 m


def test_naip_outside_us_404(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "load_naip_preview",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("US only")))
    small = {"west": 6.0, "south": 45.0, "east": 6.03, "north": 45.02}
    r = client.post("/analysis/naip-preview",
                    json={"scene_id": "x", "bbox": small, "resolution": 10})
    assert r.status_code == 404
