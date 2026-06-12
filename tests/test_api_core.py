"""API tests: health, static app, scene search, preview, time-lapse."""
import base64
import io

import numpy as np
import pytest

BB = {"west": -105.5, "south": 39.9, "east": -105.2, "north": 40.1}
DATES = {"date_start": "2024-06-01", "date_end": "2024-08-31"}


# --- health & meta ---

def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_root_lists_entry_points(client):
    d = client.get("/").json()
    assert d["docs"] == "/docs"
    assert d["web_app"] == "/app"


def test_init_db_endpoint(client):
    assert client.post("/init-db").status_code == 200


def test_openapi_schema_served(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/analysis/preview" in r.json()["paths"]


def test_swagger_docs_page(client):
    assert client.get("/docs").status_code == 200


# --- static web app ---

def test_app_index_served(client):
    r = client.get("/app/")
    assert r.status_code == 200
    assert "EcoSentinel" in r.text


def test_app_js_served(client):
    r = client.get("/app/app.js")
    assert r.status_code == 200
    assert "currentBBox" in r.text


def test_app_css_served(client):
    assert client.get("/app/style.css").status_code == 200


def test_app_unknown_file_404(client):
    assert client.get("/app/nope.js").status_code == 404


# --- scene search ---

def test_scenes_returns_results(client, mock_imagery):
    r = client.post("/analysis/scenes", json={"bbox": BB, **DATES, "max_items": 5})
    assert r.status_code == 200
    assert r.json()[0]["scene_id"] == "S2_FAKE_1"


def test_scenes_response_fields(client, mock_imagery):
    s = client.post("/analysis/scenes", json={"bbox": BB, **DATES}).json()[0]
    assert set(s) == {"scene_id", "datetime", "cloud_cover", "bbox"}


def test_scenes_rejects_bad_longitude(client):
    bad = {**BB, "west": -200}
    r = client.post("/analysis/scenes", json={"bbox": bad, **DATES})
    assert r.status_code == 422


def test_scenes_rejects_bad_latitude(client):
    bad = {**BB, "north": 95}
    r = client.post("/analysis/scenes", json={"bbox": bad, **DATES})
    assert r.status_code == 422


def test_scenes_rejects_bad_date_format(client):
    r = client.post("/analysis/scenes",
                    json={"bbox": BB, "date_start": "June 1", "date_end": "2024-08-31"})
    assert r.status_code == 422


def test_scenes_rejects_excessive_max_items(client):
    r = client.post("/analysis/scenes", json={"bbox": BB, **DATES, "max_items": 9999})
    assert r.status_code == 422


def test_scenes_rejects_bad_cloud_cover(client):
    r = client.post("/analysis/scenes",
                    json={"bbox": BB, **DATES, "max_cloud_cover": 150})
    assert r.status_code == 422


def test_scenes_upstream_failure_returns_502(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "search_scenes",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stac down")))
    r = client.post("/analysis/scenes", json={"bbox": BB, **DATES})
    assert r.status_code == 502


# --- preview ---

def test_preview_returns_png(client, mock_imagery):
    r = client.post("/analysis/preview",
                    json={"scene_id": "S2_FAKE_1", "bbox": BB, "resolution": 60})
    assert r.status_code == 200
    d = r.json()
    png = base64.b64decode(d["image_base64"])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert d["width"] == 10 and d["height"] == 10


def test_preview_bounds_are_geographic(client, mock_imagery):
    d = client.post("/analysis/preview",
                    json={"scene_id": "S2_FAKE_1", "bbox": BB, "resolution": 60}).json()
    w, s, e, n = d["bounds"]
    assert w < e and s < n


def test_preview_uses_cache_on_repeat(client, mock_imagery):
    body = {"scene_id": "S2_FAKE_1", "bbox": BB, "resolution": 60}
    client.post("/analysis/preview", json=body)
    client.post("/analysis/preview", json=body)
    assert mock_imagery["mosaic"] == 1  # second call served from disk cache


def test_preview_missing_scene_404(client, mock_imagery):
    r = client.post("/analysis/preview",
                    json={"scene_id": "missing", "bbox": BB, "resolution": 60})
    assert r.status_code == 404


def test_preview_requires_scene_id(client):
    r = client.post("/analysis/preview", json={"bbox": BB, "resolution": 60})
    assert r.status_code == 422


def test_preview_with_geometry_accepted(client, mock_imagery):
    tri = {"type": "Polygon", "coordinates": [[
        [-105.45, 39.95], [-105.25, 39.95], [-105.35, 40.05], [-105.45, 39.95]]]}
    r = client.post("/analysis/preview",
                    json={"scene_id": "S2_FAKE_1", "bbox": BB,
                          "resolution": 60, "geometry": tri})
    assert r.status_code == 200


# --- time-lapse ---

def multi_date_mock(monkeypatch, dates):
    import ecosentinel.api.routes.analysis as am
    from tests.conftest import FakeScene, RGBA, BOUNDS
    scenes = [FakeScene(scene_id=f"S2_{d}", dt=f"{d}T10:00:00+00:00") for d in dates]
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: scenes)
    monkeypatch.setattr(am, "select_covering_tiles", lambda t, b, max_tiles=8, **k: t)
    monkeypatch.setattr(am, "load_rgb_mosaic",
                        lambda *a, **k: (RGBA.copy(), list(BOUNDS)))


def test_timelapse_one_frame_per_month(client, monkeypatch):
    multi_date_mock(monkeypatch, ["2024-01-20", "2024-02-20", "2024-03-20"])
    r = client.post("/analysis/timelapse", json={
        "bbox": BB, "date_start": "2024-01-15", "date_end": "2024-03-31",
        "interval": "month"})
    assert r.status_code == 200
    assert len(r.json()["frames"]) == 3


def test_timelapse_monthly_frames_anchor_to_start_day(client, monkeypatch):
    multi_date_mock(monkeypatch, ["2024-01-20", "2024-02-20"])
    r = client.post("/analysis/timelapse", json={
        "bbox": BB, "date_start": "2024-01-15", "date_end": "2024-03-31",
        "interval": "month"})
    labels = [f["date"] for f in r.json()["frames"]]
    assert labels == ["2024-01-15", "2024-02-15"]


def test_timelapse_weekly_anchors_to_start_weekday(client, monkeypatch):
    multi_date_mock(monkeypatch, ["2024-06-04", "2024-06-12"])  # Tue, Wed next week
    r = client.post("/analysis/timelapse", json={
        "bbox": BB, "date_start": "2024-06-03", "date_end": "2024-06-30",
        "interval": "week"})  # June 3 is a Monday
    labels = [f["date"] for f in r.json()["frames"]]
    assert labels == ["2024-06-03", "2024-06-10"]


def test_timelapse_daily_one_frame_per_capture(client, monkeypatch):
    multi_date_mock(monkeypatch, ["2024-06-03", "2024-06-08", "2024-06-13"])
    r = client.post("/analysis/timelapse", json={
        "bbox": BB, "date_start": "2024-06-01", "date_end": "2024-06-30",
        "interval": "day"})
    assert len(r.json()["frames"]) == 3


def test_timelapse_rejects_bad_interval(client):
    r = client.post("/analysis/timelapse", json={
        "bbox": BB, **DATES, "interval": "yearly"})
    assert r.status_code == 422


def test_timelapse_no_scenes_404(client, monkeypatch):
    import ecosentinel.api.routes.analysis as am
    monkeypatch.setattr(am, "search_scenes", lambda *a, **k: [])
    r = client.post("/analysis/timelapse", json={"bbox": BB, **DATES})
    assert r.status_code == 404


def test_timelapse_caps_frames(client, monkeypatch):
    dates = [f"2024-06-{d:02d}" for d in range(1, 29)]
    multi_date_mock(monkeypatch, dates)
    r = client.post("/analysis/timelapse", json={
        "bbox": BB, "date_start": "2024-06-01", "date_end": "2024-06-30",
        "interval": "day", "max_frames": 5})
    assert len(r.json()["frames"]) <= 5
    assert r.json()["n_dates_available"] == 28


def test_timelapse_frame_fields(client, monkeypatch):
    multi_date_mock(monkeypatch, ["2024-06-03", "2024-06-08"])
    f = client.post("/analysis/timelapse", json={
        "bbox": BB, "date_start": "2024-06-01", "date_end": "2024-06-30",
        "interval": "day"}).json()["frames"][0]
    assert set(f) == {"date", "image_base64", "bounds", "n_tiles", "cloud_cover"}
