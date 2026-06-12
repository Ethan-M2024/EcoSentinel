"""API tests: Watchtower monitor lifecycle."""
import pytest

BB = {"west": -105.5, "south": 39.9, "east": -105.2, "north": 40.1}


@pytest.fixture
def mock_index_mean(monkeypatch):
    """Monitor checks read imagery through one function — mock it."""
    import ecosentinel.monitoring.watchtower as wt
    state = {"mean": 0.5, "date": "2026-05-01"}
    monkeypatch.setattr(wt, "aoi_index_mean",
                        lambda *a, **k: (state["mean"], state["date"]))
    return state


def make_monitor(client, **overrides):
    body = {"name": "API Test Forest", "bbox": BB, "index": "ndvi",
            "threshold_pct": 15, **overrides}
    return client.post("/monitors", json=body)


def test_create_monitor(client, mock_index_mean):
    r = make_monitor(client)
    assert r.status_code == 200
    d = r.json()
    assert d["baseline_mean"] == 0.5
    assert d["status"] == "ok"


def test_create_monitor_with_email_and_webhook(client, mock_index_mean):
    r = make_monitor(client, alert_email="x@y.com", webhook_url="https://hooks.example/z")
    d = r.json()
    assert d["alert_email"] == "x@y.com"
    assert d["webhook_url"] == "https://hooks.example/z"


def test_create_monitor_rejects_empty_name(client):
    r = make_monitor(client, name="")
    assert r.status_code == 422


def test_create_monitor_rejects_extreme_threshold(client):
    assert make_monitor(client, threshold_pct=0).status_code == 422
    assert make_monitor(client, threshold_pct=99).status_code == 422


def test_create_monitor_rejects_bad_index(client):
    assert make_monitor(client, index="fake").status_code == 422


def test_create_monitor_fails_without_baseline(client, monkeypatch):
    import ecosentinel.monitoring.watchtower as wt
    monkeypatch.setattr(wt, "aoi_index_mean", lambda *a, **k: (None, None))
    r = make_monitor(client)
    assert r.status_code == 422
    assert "baseline" in r.json()["detail"].lower()


def test_list_monitors(client, mock_index_mean):
    make_monitor(client, name="One")
    make_monitor(client, name="Two")
    names = {m["name"] for m in client.get("/monitors").json()}
    assert names == {"One", "Two"}


def test_list_monitors_json_safe_before_first_check(client, mock_index_mean):
    make_monitor(client)
    r = client.get("/monitors")  # regression: NaT/NaN once caused a 500 here
    assert r.status_code == 200
    assert r.json()[0]["last_checked"] is None


def test_check_ok_when_stable(client, mock_index_mean):
    mon = make_monitor(client).json()
    mock_index_mean.update(mean=0.48, date="2026-06-10")  # -4%, under threshold
    c = client.post(f"/monitors/{mon['id']}/check").json()
    assert c["status"] == "ok"
    assert not c["alerted"]


def test_check_alerts_on_drop(client, mock_index_mean):
    mon = make_monitor(client).json()
    mock_index_mean.update(mean=0.35, date="2026-06-10")  # -30%
    c = client.post(f"/monitors/{mon['id']}/check").json()
    assert c["alerted"]
    assert c["delta_pct"] == -30.0


def test_alert_appears_in_feed(client, mock_index_mean):
    mon = make_monitor(client).json()
    mock_index_mean.update(mean=0.3, date="2026-06-10")
    client.post(f"/monitors/{mon['id']}/check")
    feed = client.get("/monitors/alerts/feed").json()
    assert len(feed) == 1
    assert feed[0]["monitor_name"] == "API Test Forest"
    assert feed[0]["severity"] in {"critical", "high", "moderate", "low"}


def test_no_duplicate_alert_for_same_scene(client, mock_index_mean):
    mon = make_monitor(client).json()
    mock_index_mean.update(mean=0.3, date="2026-06-10")
    client.post(f"/monitors/{mon['id']}/check")
    second = client.post(f"/monitors/{mon['id']}/check").json()
    assert second["status"] == "no_new_data"
    assert len(client.get("/monitors/alerts/feed").json()) == 1


def test_check_unknown_monitor_404(client):
    r = client.post("/monitors/not-a-real-id/check")
    assert r.status_code == 404


def test_monitor_history_records_checks(client, mock_index_mean):
    mon = make_monitor(client).json()
    mock_index_mean.update(mean=0.45, date="2026-06-09")
    client.post(f"/monitors/{mon['id']}/check")
    mock_index_mean.update(mean=0.44, date="2026-06-11")
    client.post(f"/monitors/{mon['id']}/check")
    history = client.get(f"/monitors/{mon['id']}/history").json()
    assert len(history) == 2


def test_delete_monitor(client, mock_index_mean):
    mon = make_monitor(client).json()
    assert client.delete(f"/monitors/{mon['id']}").status_code == 200
    assert client.get("/monitors").json() == []


def test_check_all_endpoint(client, mock_index_mean):
    make_monitor(client, name="A")
    make_monitor(client, name="B")
    mock_index_mean.update(mean=0.49, date="2026-06-10")
    results = client.post("/monitors/check-all").json()
    assert len(results) == 2
