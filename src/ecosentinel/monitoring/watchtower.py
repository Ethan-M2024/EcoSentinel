"""
Watchtower: autonomous environmental monitoring.

Save a drawn AOI as a *monitor*. The watchtower periodically checks for new
Sentinel-2 passes, recomputes the AOI's spectral index, compares it to the
baseline captured at creation time, and raises an alert (in-app + optional
webhook) when the change exceeds the monitor's threshold.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta

import numpy as np

from ..database import db
from ..ingestion.stac_client import search_scenes, load_bands
from ..processing import indices as idx_mod

INDEX_FUNCS = {
    "ndvi": idx_mod.ndvi, "ndwi": idx_mod.ndwi, "evi": idx_mod.evi,
    "savi": idx_mod.savi, "nbr": idx_mod.nbr, "mndwi": idx_mod.mndwi,
}

BANDS_FOR = {
    "ndvi": ["nir", "red"],
    "ndwi": ["green", "nir"],
    "evi": ["nir", "red", "blue"],
    "savi": ["nir", "red"],
    "nbr": ["nir", "swir22"],
    "mndwi": ["green", "swir16"],
}

BASELINE_LOOKBACK_DAYS = 90
CHECK_LOOKBACK_DAYS = 14
MONITOR_CLOUD_MAX = 40.0
MONITOR_RESOLUTION = 60

SEVERITY_BANDS = [(40.0, "critical"), (25.0, "high"), (15.0, "moderate"), (0.0, "low")]


def aoi_index_mean(
    bbox: list[float],
    geometry: dict | None,
    index: str,
    date_start: str,
    date_end: str,
) -> tuple[float | None, str | None]:
    """Mean index value over the AOI from the least-cloudy scene in the window.

    Returns (mean, scene_date) or (None, None) if no usable scene.
    """
    scenes = search_scenes(bbox, date_start, date_end,
                           max_cloud_cover=MONITOR_CLOUD_MAX, max_items=10)
    if not scenes:
        return None, None
    scene = min(scenes, key=lambda s: s.cloud_cover)

    bands = BANDS_FOR[index]
    ds = load_bands(scene, bands=bands, bbox=bbox, resolution=MONITOR_RESOLUTION)
    idx = INDEX_FUNCS[index](ds)

    if geometry:
        from rasterio.features import geometry_mask
        ref = ds[bands[0]]
        idx_da = (idx.rio.write_crs(ref.rio.crs)
                     .rio.write_nodata(np.nan)
                     .rio.reproject("EPSG:4326"))
        arr = idx_da.values
        inside = geometry_mask([geometry], out_shape=arr.shape,
                               transform=idx_da.rio.transform(),
                               invert=True, all_touched=True)
        arr = np.where(inside, arr, np.nan)
    else:
        arr = idx.values

    valid = arr[~np.isnan(arr)]
    if len(valid) == 0:
        return None, None
    return float(np.mean(valid)), scene.datetime.date().isoformat()


def create_monitor(
    name: str,
    bbox: list[float],
    geometry: dict | None,
    index: str,
    threshold_pct: float,
    webhook_url: str | None = None,
    alert_email: str | None = None,
    check_interval_hours: int = 6,
) -> dict:
    """Create a monitor and capture its baseline from recent imagery."""
    today = date.today()
    start = (today - timedelta(days=BASELINE_LOOKBACK_DAYS)).isoformat()
    baseline_mean, baseline_date = aoi_index_mean(
        bbox, geometry, index, start, today.isoformat())
    if baseline_mean is None:
        raise ValueError(
            "Could not establish a baseline — no usable scene in the last "
            f"{BASELINE_LOOKBACK_DAYS} days for this area.")

    monitor_id = str(uuid.uuid4())
    with db() as conn:
        conn.execute("""
            INSERT INTO monitors
            (id, name, aoi_geojson, bbox_json, index_name, threshold_pct,
             webhook_url, alert_email, baseline_mean, baseline_date,
             check_interval_hours, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ok')
        """, [monitor_id, name, json.dumps(geometry) if geometry else None,
              json.dumps(bbox), index, threshold_pct, webhook_url, alert_email,
              baseline_mean, baseline_date, check_interval_hours])
    return get_monitor(monitor_id)


def get_monitor(monitor_id: str) -> dict | None:
    with db() as conn:
        df = conn.execute("SELECT * FROM monitors WHERE id = ?", [monitor_id]).df()
    if df.empty:
        return None
    return _row_to_dict(df.iloc[0])


def list_monitors() -> list[dict]:
    with db() as conn:
        df = conn.execute(
            "SELECT * FROM monitors WHERE active ORDER BY created_at DESC").df()
    return [_row_to_dict(r) for _, r in df.iterrows()]


def delete_monitor(monitor_id: str):
    with db() as conn:
        conn.execute("UPDATE monitors SET active = FALSE WHERE id = ?", [monitor_id])


def check_monitor(monitor_id: str) -> dict:
    """Check one monitor against the newest imagery. Returns check summary."""
    mon = get_monitor(monitor_id)
    if mon is None:
        raise ValueError("Monitor not found.")

    today = date.today()
    start = (today - timedelta(days=CHECK_LOOKBACK_DAYS)).isoformat()
    geometry = json.loads(mon["aoi_geojson"]) if mon["aoi_geojson"] else None
    bbox = json.loads(mon["bbox_json"])

    current_mean, scene_date = aoi_index_mean(
        bbox, geometry, mon["index_name"], start, today.isoformat())

    now = datetime.now()
    if current_mean is None:
        _update_monitor(monitor_id, now, mon["last_scene_date"],
                        mon["last_mean"], "no_recent_imagery")
        return {"monitor_id": monitor_id, "status": "no_recent_imagery",
                "scene_date": None, "current_mean": None, "delta_pct": None,
                "alerted": False}

    if scene_date == mon["last_scene_date"]:
        _update_monitor(monitor_id, now, scene_date, current_mean, mon["status"])
        return {"monitor_id": monitor_id, "status": "no_new_data",
                "scene_date": scene_date, "current_mean": round(current_mean, 4),
                "delta_pct": None, "alerted": False}

    baseline = mon["baseline_mean"]
    delta_pct = ((current_mean - baseline) / abs(baseline) * 100
                 if abs(baseline) > 1e-6 else 0.0)

    with db() as conn:
        conn.execute("""
            INSERT INTO monitor_checks (id, monitor_id, scene_date, index_mean, delta_pct)
            VALUES (?, ?, ?, ?, ?)
        """, [str(uuid.uuid4()), monitor_id, scene_date, current_mean, delta_pct])

    alerted = False
    # Alert on a *drop* exceeding the threshold (vegetation loss, water loss…)
    if delta_pct <= -mon["threshold_pct"]:
        alerted = True
        severity = next(s for t, s in SEVERITY_BANDS if abs(delta_pct) >= t)
        message = (f"{mon['index_name'].upper()} dropped {abs(delta_pct):.1f}% "
                   f"vs baseline ({baseline:.3f} → {current_mean:.3f}) "
                   f"in '{mon['name']}' on {scene_date}.")
        _raise_alert(mon, scene_date, current_mean, delta_pct, severity, message)
        _update_monitor(monitor_id, now, scene_date, current_mean, "alert")
        status = "alert"
    else:
        _update_monitor(monitor_id, now, scene_date, current_mean, "ok")
        status = "ok"

    return {"monitor_id": monitor_id, "status": status, "scene_date": scene_date,
            "current_mean": round(current_mean, 4),
            "delta_pct": round(delta_pct, 2), "alerted": alerted}


def check_due_monitors() -> list[dict]:
    """Check every active monitor whose interval has elapsed."""
    results = []
    for mon in list_monitors():
        last = mon["last_checked"]
        due = True
        if last:
            elapsed_h = (datetime.now() - datetime.fromisoformat(str(last))).total_seconds() / 3600
            due = elapsed_h >= mon["check_interval_hours"]
        if due:
            try:
                results.append(check_monitor(mon["id"]))
            except Exception as e:
                results.append({"monitor_id": mon["id"], "status": f"error: {e}"})
    return results


def list_alerts(limit: int = 50) -> list[dict]:
    with db() as conn:
        df = conn.execute(
            f"SELECT * FROM alerts ORDER BY triggered_at DESC LIMIT {limit}").df()
    return [_row_to_dict(r) for _, r in df.iterrows()]


def monitor_history(monitor_id: str, limit: int = 100) -> list[dict]:
    with db() as conn:
        df = conn.execute("""
            SELECT checked_at, scene_date, index_mean, delta_pct
            FROM monitor_checks WHERE monitor_id = ?
            ORDER BY checked_at ASC LIMIT ?
        """, [monitor_id, limit]).df()
    return [_row_to_dict(r) for _, r in df.iterrows()]


def _raise_alert(mon: dict, scene_date: str, current_mean: float,
                 delta_pct: float, severity: str, message: str):
    alert_id = str(uuid.uuid4())
    with db() as conn:
        conn.execute("""
            INSERT INTO alerts (id, monitor_id, monitor_name, scene_date,
                                baseline_mean, current_mean, delta_pct,
                                severity, message)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [alert_id, mon["id"], mon["name"], scene_date,
              mon["baseline_mean"], current_mean, delta_pct, severity, message])

    if mon.get("alert_email"):
        _send_email(
            mon["alert_email"],
            subject=f"🚨 EcoSentinel {severity.upper()} alert: {mon['name']}",
            body=(f"{message}\n\n"
                  f"Monitor: {mon['name']}\n"
                  f"Index: {mon['index_name'].upper()}\n"
                  f"Baseline: {mon['baseline_mean']:.3f} ({mon['baseline_date']})\n"
                  f"Current: {current_mean:.3f} ({scene_date})\n"
                  f"Change: {delta_pct:+.1f}%\n"
                  f"Severity: {severity}\n\n"
                  "— EcoSentinel Watchtower"),
        )

    if mon.get("webhook_url"):
        try:
            import httpx
            httpx.post(mon["webhook_url"], json={
                "source": "EcoSentinel Watchtower",
                "monitor": mon["name"],
                "severity": severity,
                "index": mon["index_name"],
                "scene_date": scene_date,
                "baseline_mean": mon["baseline_mean"],
                "current_mean": current_mean,
                "delta_pct": round(delta_pct, 2),
                "message": message,
                # Slack/Discord-compatible field
                "text": f"🚨 {message}",
                "content": f"🚨 {message}",
            }, timeout=10)
        except Exception:
            pass  # webhook failure must never break the check


def _send_email(to_addr: str, subject: str, body: str):
    """Best-effort SMTP alert email. Configured via ECOSENTINEL_SMTP_* env vars."""
    import os
    import smtplib
    from email.message import EmailMessage

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    host = os.getenv("ECOSENTINEL_SMTP_HOST")
    if not host or not to_addr:
        return
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = os.getenv("ECOSENTINEL_SMTP_FROM",
                                os.getenv("ECOSENTINEL_SMTP_USER", "ecosentinel@localhost"))
        msg["To"] = to_addr
        msg.set_content(body)
        port = int(os.getenv("ECOSENTINEL_SMTP_PORT", "587"))
        with smtplib.SMTP(host, port, timeout=15) as s:
            s.starttls()
            user = os.getenv("ECOSENTINEL_SMTP_USER")
            pw = os.getenv("ECOSENTINEL_SMTP_PASS")
            if user and pw:
                s.login(user, pw)
            s.send_message(msg)
    except Exception:
        pass  # email failure must never break the check


def _update_monitor(monitor_id: str, checked_at: datetime,
                    scene_date: str | None, mean: float | None, status: str):
    with db() as conn:
        conn.execute("""
            UPDATE monitors
            SET last_checked = ?, last_scene_date = ?, last_mean = ?, status = ?
            WHERE id = ?
        """, [checked_at, scene_date, mean, status, monitor_id])


def _row_to_dict(row) -> dict:
    import pandas as pd

    d = {}
    for k, v in row.items():
        try:
            if pd.isna(v):  # catches NaN, NaT, None, pd.NA in every dtype
                d[k] = None
                continue
        except (TypeError, ValueError):
            pass
        if hasattr(v, "isoformat"):
            d[k] = v.isoformat()
        elif isinstance(v, (np.integer,)):
            d[k] = int(v)
        elif isinstance(v, (np.floating, float)):
            d[k] = None if (np.isnan(v) or np.isinf(v)) else float(v)
        elif isinstance(v, np.bool_):
            d[k] = bool(v)
        else:
            d[k] = v
    return d
