# Methods & Data Sources

The science behind each output, with honest accuracy notes.

## Data sources

| Source | Product | Resolution | Access |
|---|---|---|---|
| ESA Sentinel-2 L2A | Surface reflectance, 12 bands | 10–20 m, 2–5 day revisit | Element84 Earth Search STAC (no auth) |
| USDA NAIP | Aerial RGB+NIR | ~0.6–1 m, every 2–3 yrs, US | Microsoft Planetary Computer |
| USGS 3DEP | Lidar DEMs + NED ladder | 1–60 m, US | The National Map API → public S3 |
| Copernicus GLO-30 | Global DSM | 30 m | AWS Open Data |

All scenes are atmospherically corrected L2A surface reflectance. Baselines
≥ 04.00 store reflectance with a +1000 offset which is removed on load.

## Spectral indices

| Index | Formula | Reference |
|---|---|---|
| NDVI | (NIR−Red)/(NIR+Red) | Rouse et al. 1974 |
| EVI | 2.5(NIR−Red)/(NIR+6Red−7.5Blue+1) | Huete et al. 2002 |
| SAVI | 1.5(NIR−Red)/(NIR+Red+0.5) | Huete 1988 |
| NDWI | (Green−NIR)/(Green+NIR) | McFeeters 1996 |
| MNDWI | (Green−SWIR1)/(Green+SWIR1) | Xu 2006 |
| NBR | (NIR−SWIR2)/(NIR+SWIR2) | Key & Benson 2006 |

SWIR bands (20 m native) are resampled to the visible grid before
computation. Outputs are clipped to [−1, 1].

**Validation built into the test suite:** water bodies produce negative NDVI
and strongly positive NDWI/MNDWI; dense canopy produces high NDVI/EVI; burned
signatures produce negative NBR (verified against Lake Tahoe and synthetic
spectra).

## Change detection

Pixel-wise index difference between the clearest scene of each period, on a
common reprojected grid. Pixels with |Δ| > 0.1 count as significant
loss/gain; areas derive from pixel counts × pixel area. Severity grades the
absolute mean change: ≥0.3 critical, ≥0.2 high, ≥0.1 moderate, ≥0.05 low.

*Caveats:* two-date comparison inherits phenology (compare like seasons),
residual cloud, and snow effects. For trend work, use the time-series tool
across many dates instead of a single pair.

## Carbon estimation

Aboveground biomass from NDVI via a logistic model
(AGB = 140/(1+e^(−3.2(NDVI−0.5))) Mg/ha, parameterized from published
meta-analyses of optical AGB studies), carbon fraction 0.47 (IPCC 2006 Tier
1), CO₂-equivalent ×3.667.

*This is a screening-level estimate.* Optical indices saturate over dense
canopy and the calibration targets forests — croplands, wetlands, and lawns
will be biased. The sign and relative magnitude of change are far more
reliable than absolute tonnage. For inventory-grade numbers you'd fuse lidar
(e.g., GEDI) and field plots.

## Time series (zonal statistics)

For each available capture date, the least-cloudy scene is loaded, the index
computed at 60 m, clipped to the AOI geometry, and summarized (mean, median,
std, min, max, n). Scene-level cloud filtering applies, but pixel-level
clouds within accepted scenes are *not* yet masked from statistics — prefer
low cloud thresholds, and treat single-date outliers with suspicion.

## Terrain

Elevations come unmodified from the source DEMs (USGS NED/3DEP are NAVD88
orthometric heights; GLO-30 is EGM2008). Hillshade uses Horn's method
(azimuth 315°, altitude 45°) with the cell size matched to each product.
Point queries sample the nearest cell of the finest available product and
fall back to GLO-30 globally. Spot checks: Pikes Peak within metres,
Badwater Basin correctly below sea level.

## Watchtower monitoring

A monitor's baseline is the AOI's mean index from the least-cloudy scene of
the 90 days before creation. Each check compares the newest scene (last 14
days, ≤40 % cloud) against baseline; relative drops past the threshold raise
an alert (severity banded at 15/25/40 %). One alert per scene — a scene
already evaluated never re-alerts. Note the baseline is a single epoch:
seasonal cycles can trigger alerts (a deciduous forest in November *is* below
its summer baseline). Pick thresholds accordingly, or baseline in the same
season you care about.
