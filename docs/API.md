# EcoSentinel REST API Reference

Base URL: `http://localhost:8000` · Interactive docs: `/docs` (Swagger) and `/redoc`.

All POST bodies are JSON. The common `bbox` object is:

```json
{"west": -105.5, "south": 39.9, "east": -105.2, "north": 40.1}
```

`geometry` is an optional GeoJSON Polygon/MultiPolygon; when given, outputs
clip to the exact shape (transparent / NaN outside).

---

## Meta

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness + version |
| GET | `/` | Entry-point listing |
| POST | `/init-db` | (Re)create database schema |
| GET | `/app/` | The web application |

## Imagery

### `POST /analysis/scenes`
Search Sentinel-2 scenes.

```json
{"bbox": {…}, "date_start": "2024-06-01", "date_end": "2024-08-31",
 "max_cloud_cover": 20, "max_items": 50}
```
→ `[{scene_id, datetime, cloud_cover, bbox}]`

### `POST /analysis/preview`
True-color PNG preview. Mosaics all tiles within ±7 days of the scene's date
for full coverage across orbit boundaries.

```json
{"scene_id": "S2A_13TDE_20240830_0_L2A", "bbox": {…},
 "resolution": 60, "geometry": null}
```
→ `{scene_id, image_base64, bounds, width, height}` — bounds are the image's
true EPSG:4326 footprint.

### `POST /analysis/naip-preview`
1 m NAIP aerial imagery (US only; area must be roughly town-sized).
Same body as preview (`scene_id` ignored) →
`{image_base64, bounds, width, height, capture_date, source}`.

### `POST /analysis/download`
Same body as preview → **GeoTIFF** (RGB, EPSG:4326) as `image/tiff`
attachment.

### `POST /analysis/timelapse`
```json
{"bbox": {…}, "date_start": "2024-01-15", "date_end": "2024-12-31",
 "interval": "month", "resolution": 120, "max_cloud_cover": 30,
 "max_frames": 60, "geometry": null}
```
`interval`: `day` | `week` | `month`. Frames anchor to `date_start`
(start Jan 15 → monthly frames on the 15th). →
`{frames: [{date, image_base64, bounds, n_tiles, cloud_cover}], n_dates_available}`

## Analysis

### `POST /analysis/index-map`
```json
{"bbox": {…}, "date_start": "…", "date_end": "…", "index": "ndvi",
 "resolution": 60, "max_cloud_cover": 20, "geometry": null,
 "scene_id": null}
```
`index`: `ndvi|ndwi|evi|savi|nbr|mndwi`. `scene_id` pins an exact scene;
otherwise the clearest in range is used. →
`{scene_id, date, index, image_base64, bounds, stats:{mean,std,min,max,pct_positive}}`

### `POST /analysis/index-map/download`
Same body → float32 GeoTIFF of index values (NaN nodata).

### `POST /analysis/timeseries`
Same body as index-map → zonal statistics for every available date:

```json
{"index": "ndvi", "n_dates": 7,
 "rows": [{"date", "scene_id", "cloud_cover", "mean", "std",
           "min", "max", "median", "n_pixels"}]}
```

### `POST /analysis/change-map`
```json
{"bbox": {…}, "date_before_start": "2023-06-01", "date_before_end": "2023-08-31",
 "date_after_start": "2024-06-01", "date_after_end": "2024-08-31",
 "index": "ndvi", "resolution": 60, "max_cloud_cover": 20, "geometry": null}
```
`index`: `ndvi|ndwi|nbr`. → change raster PNG + `{mean_change, pct_loss,
pct_gain, area_loss_km2, area_gain_km2, severity, date_before, date_after}`

### `POST /analysis/change-map/download`
Same body → float32 GeoTIFF of the delta (positive = gain).

### `POST /analysis/carbon`
Same period body as change-map → `{total_carbon_before_Mg,
total_carbon_after_Mg, net_carbon_change_Mg, co2_equivalent_change_Mg,
mean_density_*, trend}`

## Terrain

### `POST /analysis/dem`
```json
{"bbox": {…}, "style": "hillshade", "source": "usgs1m", "geometry": null}
```
`style`: `elevation` | `hillshade`. `source`: `usgs1m | usgs3m | usgs5m |
usgs10m | usgs30m | usgs60m | 3dep | glo30`. →
`{image_base64, bounds, style, elevation_min_m, elevation_max_m,
elevation_mean_m, source}`

### `POST /analysis/dem/download`
Same body → float32 elevation GeoTIFF.

### `POST /analysis/elevation-point`
```json
{"lat": 38.8409, "lon": -105.0423, "source": "usgs1m"}
```
→ `{elevation_m, elevation_ft, lat, lon, source}`. Falls back to the global
DEM automatically when the chosen source has no data at the point.

## Watchtower

### `POST /monitors`
```json
{"name": "North Ridge Forest", "bbox": {…}, "geometry": null,
 "index": "ndvi", "threshold_pct": 15,
 "webhook_url": null, "alert_email": null, "check_interval_hours": 6}
```
Captures a baseline from the last 90 days and arms the monitor. → the monitor
record (id, baseline_mean, baseline_date, status…).

| Method | Path | Purpose |
|---|---|---|
| GET | `/monitors` | List active monitors with status |
| DELETE | `/monitors/{id}` | Deactivate a monitor |
| POST | `/monitors/{id}/check` | Check against newest imagery now |
| POST | `/monitors/check-all` | Check every due monitor |
| GET | `/monitors/{id}/history` | Time series of past checks |
| GET | `/monitors/alerts/feed` | Recent alerts, newest first |

A check returns `{monitor_id, status, scene_date, current_mean, delta_pct,
alerted}`. `status` ∈ `ok | alert | no_new_data | no_recent_imagery`.
Alerts dispatch to the webhook and email if configured.

## Errors

Errors use FastAPI's standard envelope `{"detail": "…"}`.

| Code | Meaning |
|---|---|
| 404 | No scenes / no coverage / unknown id |
| 422 | Validation failure (bad bbox, dates, enum values, area too large) |
| 502 | Upstream data source failed (STAC, USGS, S3) |
