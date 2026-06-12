# EcoSentinel Architecture

```
                          ┌────────────────────────────────────────────┐
                          │                Browser                     │
                          │  Leaflet map · Leaflet.draw · vanilla JS   │
                          │  (src/ecosentinel/web/static)              │
                          └────────────────┬───────────────────────────┘
                                           │ JSON / PNG-base64 / GeoTIFF
                          ┌────────────────▼───────────────────────────┐
                          │            FastAPI (api/)                  │
                          │  routes/analysis.py   routes/monitors.py   │
                          │  + background Watchtower scheduler         │
                          └───────┬──────────────┬─────────────────────┘
                                  │              │
              ┌───────────────────▼──┐      ┌────▼──────────────────────┐
              │  ingestion/          │      │  monitoring/watchtower.py │
              │  stac_client.py      │      │  baselines · checks ·     │
              │  search / mosaic /   │      │  alerts · email · webhook │
              │  NAIP / DEM / sample │      └────┬──────────────────────┘
              └───────┬──────────────┘           │
                      │                          │
        ┌─────────────▼────────────┐    ┌────────▼─────────┐
        │ processing/ & ml/        │    │  DuckDB           │
        │ indices · preprocess ·   │    │  scenes, analyses │
        │ change detect · carbon · │    │  monitors, checks │
        │ classifier               │    │  alerts           │
        └─────────────┬────────────┘    └──────────────────┘
                      │
        ┌─────────────▼───────────────────────────────────────────┐
        │                 External data (all free)                │
        │  Element84 Earth Search STAC  → Sentinel-2 L2A COGs     │
        │  Microsoft Planetary Computer → NAIP 1 m, 3DEP lidar    │
        │  USGS The National Map API    → 1m/3m/5m/10m/30m/60m DEM│
        │  Copernicus GLO-30 (AWS)      → global 30 m DEM         │
        └─────────────────────────────────────────────────────────┘
```

## Key design decisions

**COG streaming, never full-scene downloads.** All rasters are Cloud-Optimized
GeoTIFFs read via HTTP range requests — only the window covering the AOI, at
an overview level matched to the view size, ever crosses the network. A
"download" of a county-sized NDVI map moves a few hundred KB, not gigabytes.

**Mosaic correctness.** Sentinel-2 tiles are ~110 km wide and adjacent orbits
are flown on different days, so full coverage requires mosaicking across a
±7-day window. Tiles declare 0 as nodata before merging (so swath-edge black
wedges never overwrite real data), are greedily trimmed to the minimal
covering set, fetched in parallel, and merged nearest-date/least-cloud first.
Output is RGBA: true data gaps become transparency, never fake black.

**Reflectance handling.** Sentinel-2 processing baseline ≥ 04.00 stores BOA
reflectance with a +1000 offset; the loader subtracts it unless the provider
already has. Mixed-resolution bands (10 m visible vs 20 m SWIR) are resampled
onto one grid before any cross-band math.

**Stateless analysis + immutable cache.** Every analysis recomputes from
source COGs — there is no scene store to go stale. Because published scenes
never change, each rendered (scene, bbox, resolution, geometry) result is
cached on disk forever; repeat views and time-lapse rebuilds are instant.

**DuckDB for persistence.** Zero-server, single-file, SQL. Stores scene
metadata, analysis records, and the entire Watchtower state (monitors,
check history, alerts). Schema creates itself lazily on first touch.

**Watchtower scheduling.** An asyncio background task ticks every 30 minutes
and checks monitors whose interval has elapsed. State lives in DuckDB, so the
process can die and catch up on next start. `run_watchtower_check.sh` runs the
same check headlessly for cron — alerts without any server running.
Deduplication: a scene already evaluated never re-alerts.

**Frontend without a framework.** ~700 lines of vanilla JS + Leaflet. The map
lives entirely client-side; the server only ever answers data questions. No
build step, no node_modules.

## Module map

| Path | Responsibility |
|---|---|
| `ingestion/stac_client.py` | All external data: STAC search, band/visual/NAIP/DEM loading, mosaicking, tile selection, point sampling |
| `processing/indices.py` | NDVI, NDWI, EVI, SAVI, NBR, MNDWI |
| `processing/preprocess.py` | Cloud masks (SCL), normalization, ML reshaping |
| `ml/change_detection.py` | Pixel-delta change with severity grading |
| `ml/carbon_model.py` | NDVI→biomass→carbon (IPCC Tier-1) |
| `ml/classifier.py` | Random-Forest land cover (7 classes) |
| `monitoring/watchtower.py` | Monitors, baselines, checks, alerts, email/webhook |
| `api/` | FastAPI app, request/response schemas, routes |
| `web/static/` | Leaflet single-page app |
| `cache.py` | Immutable disk cache |
| `database.py` | DuckDB schema + helpers |
| `cli.py` | `api`, `dashboard`, `init-db`, `check-monitors`, `search-scenes`, `train-classifier` |

## Testing

171 tests (`pytest`): 71 exercise the science/storage layers directly,
100 exercise every API route through FastAPI's TestClient with all network
calls mocked. The suite runs offline in ~8 s.
