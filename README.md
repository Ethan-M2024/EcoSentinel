# 🌍 EcoSentinel

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-171%20passing-brightgreen.svg)](docs/DEVELOPMENT.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688.svg)](https://fastapi.tiangolo.com/)
[![Data: 100% free](https://img.shields.io/badge/data-100%25%20free%2C%20no%20API%20keys-orange.svg)](docs/METHODS.md)

**Google Alerts for the Earth.** Draw a shape around any forest, lake, or
landscape on the planet — EcoSentinel watches every new Sentinel-2 satellite
pass and **alerts you when it changes**. Behind it sits a complete
remote-sensing workbench: spectral analysis, change detection, time-lapse,
1 m aerial imagery, lidar terrain, and analysis-ready GeoTIFF/CSV exports.

Self-hosted. No accounts. No API keys. Runs on a laptop.

> Conservation groups, fire districts, and watershed managers pay enterprise
> prices for satellite change alerts — or check manually. EcoSentinel does it
> with free ESA, USGS, and USDA data.

![EcoSentinel map with live Sentinel-2 imagery](docs/img/map.png)

| A year over Boulder, CO — one GIF | A real alert on a real NDVI drop |
|---|---|
| ![Monthly time-lapse](docs/img/timelapse.gif) | ![Watchtower alert](docs/img/watchtower.png) |

*1 m USGS lidar hillshade, streamed and styled on demand — click any point for elevation:*

![1 m lidar hillshade](docs/img/hillshade.png)

---

## Quickstart

```bash
git clone https://github.com/Ethan-M2024/EcoSentinel.git
cd EcoSentinel
pip install -r requirements.txt
./run_web.sh        # opens http://localhost:8000/app when the server is ready
```

```bash
pytest              # 171 tests, fully offline, ~8 seconds
```

Python ≥ 3.10. Every data source is free and anonymous — there is nothing to
sign up for.

---

## 🛰️ The Watchtower

1. **Draw** a polygon around your area — or upload a GeoJSON boundary from QGIS/ArcGIS
2. **Arm** a monitor: *"alert me if NDVI drops 15 % below baseline"*
3. **Forget it** — a scheduler checks every new satellite pass automatically
4. **Get alerted** — in-app feed, email (SMTP), and webhooks (Slack / Discord / Zapier)

Monitors live in the database, not the app. Close everything, relaunch days
later, and overdue checks catch up within 30 seconds. For alerting with no
server running at all, one cron line drives the headless checker:

```cron
0 */6 * * * /path/to/EcoSentinel/run_watchtower_check.sh >> /tmp/ecosentinel_watch.log 2>&1
```

The alert in the screenshot above is real: the monitor baselined Boulder's
foothills in April, then flagged a 17.7 % NDVI drop on the next clear pass.

## The workbench

| Module | Capability |
|---|---|
| **Interactive map** | Native Leaflet — pan anywhere, draw/upload AOIs, zero page reloads |
| **Imagery** | Sentinel-2 (10 m, global, 2–5 day revisit) + NAIP aerial (~1 m, US) |
| **Time-lapse** | Daily / weekly / monthly playback, frames anchored to your start date |
| **Spectral analysis** | NDVI · NDWI · EVI · SAVI · NBR · MNDWI, with plain-language interpretation |
| **Zonal time series** | Index statistics over your AOI for every capture date → chart + CSV |
| **Change detection** | Pixel-level before/after maps with severity grading, % area, km² |
| **Carbon screening** | IPCC Tier-1 biomass carbon + CO₂-equivalent change |
| **Terrain** | Full USGS DEM ladder (1 / 3 / 5 / 10 / 30 / 60 m) + global Copernicus 30 m; hillshade; click-to-query elevation in m & ft |
| **Pro exports** | Float32 GeoTIFFs (indices, change, imagery, DEM) and CSV — straight into QGIS, ArcGIS, pandas, R |

## Engineering highlights

Things under the hood that took actual problem-solving:

- **COG streaming, never scene downloads.** Every raster is read as
  HTTP range requests against Cloud-Optimized GeoTIFFs, windowed to the AOI
  at an overview level matched to the view. A county-scale NDVI map moves
  hundreds of KB, not gigabytes.
- **Mosaicking that survives reality.** Sentinel-2 tiles are 110 km wide and
  adjacent *orbits are flown on different days* — so full coverage mosaics
  across a ±7-day window, declares nodata before merging (swath-edge black
  wedges never overwrite real data), greedily selects the minimal covering
  tile set, fetches in parallel, and renders true gaps as transparency.
- **Radiometric correctness.** Handles the Sentinel-2 baseline ≥ 04.00
  reflectance offset and resamples mixed-resolution bands (10 m visible vs
  20 m SWIR) onto a common grid before any cross-band math — the bug class
  that silently breaks NBR/MNDWI in naive implementations.
- **Immutable-data caching.** Published scenes never change, so every
  rendered (scene, bbox, resolution, geometry) result caches to disk forever.
  Rebuilding a 12-frame time-lapse drops from minutes to milliseconds.
- **Async where it counts.** Time-lapse frames build concurrently
  (semaphore-bounded), each frame's tiles download in parallel threads, and
  the Watchtower scheduler runs as a supervised asyncio background task.
- **Validated science.** The test suite encodes ground truth: water yields
  negative NDVI and strongly positive NDWI (checked against Lake Tahoe),
  burns drive NBR negative, Death Valley reads below sea level, Pikes Peak
  reads ~4,300 m. See [docs/METHODS.md](docs/METHODS.md) for formulas,
  references, and honest accuracy caveats.
- **171 offline tests in ~8 s.** 71 exercise the science/storage layers; 100
  drive every REST route through FastAPI's TestClient with the network fully
  mocked — validation failures, upstream outages, cache hits, and alert
  deduplication included.

## Data sources (all free, no signup)

| Provider | Data |
|---|---|
| ESA / Element84 Earth Search | Sentinel-2 L2A surface reflectance via STAC |
| USDA / Microsoft Planetary Computer | NAIP ~1 m aerial imagery (US) |
| USGS The National Map | 3DEP lidar + NED DEMs, 1 m → 60 m (US) |
| Copernicus / AWS Open Data | GLO-30 global 30 m DEM |

## API

The web app is a thin client over a documented REST API — everything it does,
your scripts can do (`http://localhost:8000/docs` for interactive Swagger):

```bash
# Arm a monitor on a forest
curl -X POST http://localhost:8000/monitors -H "Content-Type: application/json" -d '{
  "name": "North Ridge Forest",
  "bbox": {"west": -105.45, "south": 39.95, "east": -105.3, "north": 40.05},
  "index": "ndvi", "threshold_pct": 15,
  "webhook_url": "https://hooks.slack.com/services/XXX"}'

# NDVI zonal time series — one row per capture date, ready for pandas
curl -X POST http://localhost:8000/analysis/timeseries -H "Content-Type: application/json" -d '{
  "bbox": {"west": -105.35, "south": 39.95, "east": -105.28, "north": 40.0},
  "date_start": "2024-06-01", "date_end": "2024-08-31", "index": "ndvi"}'
```

## Documentation

| Doc | Contents |
|---|---|
| [User Guide](docs/USER_GUIDE.md) | Every feature, step by step |
| [API Reference](docs/API.md) | All endpoints with request/response shapes |
| [Architecture](docs/ARCHITECTURE.md) | System design and the decisions behind it |
| [Methods](docs/METHODS.md) | Formulas, literature references, accuracy caveats |
| [Development](docs/DEVELOPMENT.md) | Setup, test conventions, how to extend |

## Project structure

```
src/ecosentinel/
├── ingestion/      # STAC search, COG streaming, mosaicking, NAIP, DEMs
├── processing/     # Spectral indices, cloud masking, preprocessing
├── ml/             # Change detection, carbon model, land-cover classifier
├── monitoring/     # Watchtower: baselines, checks, alerts, email/webhook
├── api/            # FastAPI routes + pydantic schemas
├── web/static/     # Leaflet single-page app (vanilla JS, no build step)
├── cache.py        # Immutable disk cache
└── database.py     # DuckDB persistence (zero-server)
tests/              # 171 tests — science, storage, and every API route
docs/               # Full documentation
```

## Stack

**Python** · FastAPI · rasterio / rioxarray / xarray · pystac-client ·
shapely · scikit-learn · DuckDB · **Leaflet + vanilla JS** (no build step)

## License

MIT — see [LICENSE](LICENSE).

---

*Built by [Ethan Muhlestein](https://github.com/Ethan-M2024) — geospatial
data science, remote sensing, and Python engineering.*
