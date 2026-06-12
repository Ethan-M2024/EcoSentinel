# EcoSentinel User Guide

Everything in the web app (`http://localhost:8000/app`), explained.

---

## 1. The Map

- **Pan/zoom anywhere on Earth.** The visible frame is your default Area of
  Interest (AOI) — searches and analyses use whatever is in view.
- **Basemaps:** toggle between Street Map and Esri Satellite (top-right
  layers control).
- **Nothing ever reloads.** The map is a native Leaflet client; only data
  requests travel to the server.

## 2. Areas of Interest (AOI)

| Action | How |
|---|---|
| Draw a polygon or rectangle | ⬠ / ▢ tools on the map's left edge |
| Use your own boundary | **⬆ Load AOI from GeoJSON file** (Polygon/MultiPolygon from QGIS, ArcGIS, etc.) |
| Export your drawn shape | **⬇ geojson** button in the orange AOI badge |
| Remove the shape | **remove** in the badge, or the map's trash tool |

When a shape is active, **every** search, preview, time-lapse, analysis, and
export clips to it exactly — pixels outside are transparent / NaN.

## 3. Finding & Viewing Imagery

1. Set **Imagery From / To** dates and the **Max Cloud Cover** slider.
2. Click **🔍 Search Scenes in View** — every capture date appears as a card
   (Sentinel-2 revisits each spot every 2–5 days; days between passes have no
   data, that's the satellite, not the app).
3. Pick a **Preview Resolution** (10 m sharpest/slowest → 120 m fastest) and
   click **Load** on a date. The true-color image drapes onto the map.
4. **Overlay Opacity** blends it against the basemap.
5. **⬇ Download GeoTIFF** exports the loaded mosaic, georeferenced, ready for
   QGIS/ArcGIS.

Views spanning multiple satellite tracks are mosaicked automatically across a
±7-day window (adjacent orbits are flown on different days).

### 1 m aerial imagery (US)
Zoom to a town-sized view and click **🇺🇸 NAIP 1 m Aerial**. NAIP is USDA
aerial photography (~0.6–1 m) — sharp enough to see individual trees. US only.

## 4. Time-lapse

1. Set the date range, cloud limit, resolution, and **Time-lapse Step**
   (monthly / weekly / daily).
2. Frames anchor to your start date: begin Jan 15 → monthly frames land on
   the 15th; begin on a Monday → weekly frames start Mondays.
3. Click **🎬 Build Time-lapse**, then scrub the slider or press **▶ Play**.

Each frame is a full-coverage mosaic of the clearest tiles in its period.
Frames are cached on disk — rebuilding a time-lapse you've seen is instant.

## 5. Analysis Tools

### Index Map
Pick an index and click **🌿 Index Map**:

| Index | Use for | Reading it |
|---|---|---|
| NDVI | General vegetation health | 0.6+ dense; 0.2–0.4 grass; ~0 bare; <0 water/snow |
| EVI | Dense canopy detail | Keeps differentiating where NDVI saturates |
| SAVI | Arid/sparse vegetation | Corrects bright-soil background |
| NDWI | Open water | Positive = water |
| MNDWI | Water in urban areas | Doesn't confuse buildings with water |
| NBR | Burn severity | Healthy 0.4+; fresh burns strongly negative |

If you loaded a specific date from the scene list, the index uses that exact
scene; otherwise it auto-picks the clearest in range. Results include a
plain-language interpretation. **⬇ Index GeoTIFF** exports real float32
values (NaN nodata) for GIS work.

### Time Series (zonal statistics)
**📈 Time Series** computes index stats over your AOI for *every* available
date in range — mean, median, std, min/max, pixel count, cloud %. Renders an
inline chart and **⬇ CSV** for Excel/pandas/R.

### Change Map
Set a **Compare-to Period** (the "before"), then **🔄 Change Map**. The app
picks the clearest scene from each period and paints the pixel-wise
difference: red = loss, green = gain, with % area and km² affected plus a
severity grade. **⬇ Change GeoTIFF** exports the delta raster.

### Carbon Stats
**🌳 Carbon Stats** estimates aboveground biomass carbon for both periods and
the CO₂-equivalent change. Forest-calibrated, IPCC Tier-1 — treat as
screening-level: trust the trend more than the exact tonnage.

## 6. Terrain / DEM

Choose a source, then **🗻 Elevation Map** (color-coded) or **⛰️ Hillshade**
(shaded relief):

| Source | Resolution | Coverage |
|---|---|---|
| USGS 1 m DEM | 1 m lidar | Most of the lower-48 US |
| USGS 1/9″ | ~3 m | US, patchy legacy projects |
| USGS IFSAR | 5 m | Alaska |
| USGS 1/3″ | ~10 m | Full US |
| USGS 1″ | ~30 m | Full US |
| USGS 2″ | ~60 m | Alaska |
| Copernicus GLO-30 | 30 m | **Global** |

- Fine products are project-based; if the app reports no coverage, step down
  a resolution or switch to the global source.
- Large views auto-downsample via overview pyramids; views wider than ~45 km
  need the 10 m+ products.
- **Click anywhere on a loaded DEM** to read the elevation at that exact
  point, in meters and feet.
- **⬇ Download DEM GeoTIFF** exports the clipped elevation raster.

## 7. Watchtower (automatic monitoring)

1. Draw/load an AOI and name it.
2. Choose the index to watch and the alert threshold
   ("alert when NDVI drops 15% below baseline").
3. Optionally add an **email** (needs SMTP settings in `.env`) and/or a
   **webhook URL** (Slack / Discord / Zapier).
4. **➕ Create Monitor** — the app captures a baseline from the last 90 days
   of imagery and starts watching.

The server checks each monitor on its interval (default 6 h) whenever it's
running, and **catches up on startup** if it was off. For fully unattended
alerting, schedule the headless checker:

```cron
0 */6 * * * /path/to/EcoSentinel/run_watchtower_check.sh >> /tmp/ecosentinel_watch.log 2>&1
```

Each monitor card shows its status (✅ OK / 🚨 ALERT), supports **Check now**,
**Show** (draws its boundary on the map), and **Delete**. Alerts accumulate
in the feed; checks build a queryable history per monitor.

## 8. Tips

- First load of any preview is the slow one — everything is cached forever
  after (satellite scenes never change).
- Hard-refresh the browser (Cmd+Shift+R) after updating the app.
- The Streamlit analytics dashboard still exists: `./run_dashboard.sh`.
