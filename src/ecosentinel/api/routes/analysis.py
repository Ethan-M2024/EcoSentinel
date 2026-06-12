"""Analysis endpoints: scene search, index computation, change detection, carbon."""
from __future__ import annotations

import numpy as np
from fastapi import APIRouter, HTTPException

import base64
import io

from ...cache import cache_key, cache_get, cache_put
from ...ingestion.stac_client import (
    search_scenes, load_bands, load_rgb_preview, get_scene_by_id,
    search_scenes_window, load_rgb_mosaic, select_covering_tiles,
    load_naip_preview, load_dem, hillshade,
)
from ...processing.indices import compute_all
from ...ml.change_detection import detect_change
from ...ml.carbon_model import carbon_sequestration_delta
from ...processing import indices as idx_mod
from ..schemas import (
    SceneSearchRequest, AnalysisRequest, ChangeDetectionRequest,
    SceneResponse, AnalysisResponse, IndexStats, ChangeResponse, CarbonResponse,
    PreviewRequest, PreviewResponse,
    TimelapseRequest, TimelapseFrame, TimelapseResponse,
    IndexMapRequest, IndexMapResponse, ChangeMapRequest, ChangeMapResponse,
)

INDEX_FUNCS = {
    "ndvi": idx_mod.ndvi, "ndwi": idx_mod.ndwi, "evi": idx_mod.evi,
    "savi": idx_mod.savi, "nbr": idx_mod.nbr, "mndwi": idx_mod.mndwi,
}

INDEX_STYLE = {
    "ndvi": ("RdYlGn", -0.2, 0.9),
    "evi": ("RdYlGn", -0.2, 0.9),
    "savi": ("RdYlGn", -0.2, 0.9),
    "nbr": ("RdYlGn", -0.5, 0.9),
    "ndwi": ("RdBu", -0.5, 0.5),
    "mndwi": ("RdBu", -0.5, 0.5),
}

router = APIRouter(prefix="/analysis", tags=["analysis"])


@router.post("/scenes", response_model=list[SceneResponse])
async def search(req: SceneSearchRequest):
    """Search for available Sentinel-2 scenes over AOI."""
    try:
        scenes = search_scenes(
            bbox=req.bbox.to_list(),
            date_start=req.date_start,
            date_end=req.date_end,
            max_cloud_cover=req.max_cloud_cover,
            max_items=req.max_items,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"STAC search failed: {e}")

    return [
        SceneResponse(
            scene_id=s.scene_id,
            datetime=s.datetime.isoformat(),
            cloud_cover=s.cloud_cover,
            bbox=s.bbox,
        )
        for s in scenes
    ]


def _encode_png(img) -> str:
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


@router.post("/preview", response_model=PreviewResponse)
async def preview(req: PreviewRequest):
    """Render a true-color PNG preview covering the full bbox/shape.

    Automatically mosaics all tiles captured the same day, so views that span
    Sentinel-2 tile borders still get complete coverage.
    """
    key = cache_key("preview", req.scene_id, req.bbox.to_list(),
                    req.resolution, req.geometry)
    cached = cache_get(key)
    if cached:
        return PreviewResponse(**cached)

    scene = get_scene_by_id(req.scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail=f"Scene '{req.scene_id}' not found.")
    try:
        tiles = search_scenes_window(scene, req.bbox.to_list(), days=7)
        tiles = select_covering_tiles(tiles, req.bbox.to_list(), max_tiles=10)
        img, bounds = load_rgb_mosaic(
            tiles,
            bbox=req.bbox.to_list(),
            resolution=req.resolution,
            geometry=req.geometry,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Preview render failed: {e}")

    payload = dict(
        scene_id=scene.scene_id,
        image_base64=_encode_png(img),
        bounds=bounds,
        width=img.shape[1],
        height=img.shape[0],
    )
    cache_put(key, payload)
    return PreviewResponse(**payload)


def _colorize(arr: np.ndarray, cmap_name: str, vmin: float, vmax: float,
              alpha_mask: np.ndarray | None = None) -> np.ndarray:
    """Map a float array to an RGBA uint8 image; NaN pixels become transparent."""
    import matplotlib
    from matplotlib.colors import Normalize

    cmap = matplotlib.colormaps[cmap_name]
    norm = Normalize(vmin=vmin, vmax=vmax, clip=True)
    rgba = (cmap(norm(np.nan_to_num(arr, nan=vmin))) * 255).astype("uint8")
    rgba[..., 3] = np.where(np.isnan(arr), 0, 255).astype("uint8")
    if alpha_mask is not None:
        rgba[..., 3] = np.minimum(rgba[..., 3], alpha_mask)
    return rgba


def _best_scene(bbox, date_start, date_end, max_cloud):
    scenes = search_scenes(bbox=bbox, date_start=date_start, date_end=date_end,
                           max_cloud_cover=max_cloud, max_items=10)
    if not scenes:
        return None
    return min(scenes, key=lambda s: s.cloud_cover)


def _scene_for_request(req):
    """Honor an explicitly selected scene; otherwise auto-pick the clearest."""
    if getattr(req, "scene_id", None):
        scene = get_scene_by_id(req.scene_id)
        if scene is not None:
            return scene
    return _best_scene(req.bbox.to_list(), req.date_start, req.date_end,
                       req.max_cloud_cover)


def _index_da_4326(scene, index: str, bbox, resolution: int):
    """Load bands, compute index, reproject to EPSG:4326. Returns DataArray."""
    bands = _bands_for_index(index)
    ds = load_bands(scene, bands=bands, bbox=bbox, resolution=resolution)
    idx = INDEX_FUNCS[index](ds)
    ref = ds[bands[0]]
    idx = idx.rio.write_crs(ref.rio.crs)
    idx = idx.rio.write_nodata(np.nan)
    return idx.rio.reproject("EPSG:4326")


@router.post("/index-map", response_model=IndexMapResponse)
async def index_map(req: IndexMapRequest):
    """Render a colorized spectral index map (e.g. NDVI) for the least-cloudy scene."""
    from ...ingestion.stac_client import _shape_mask

    scene = _scene_for_request(req)
    if scene is None:
        raise HTTPException(status_code=404, detail="No scenes found for criteria.")
    try:
        idx4326 = _index_da_4326(scene, req.index, req.bbox.to_list(), req.resolution)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Index computation failed: {e}")

    arr = idx4326.values
    left, bottom, right, top = idx4326.rio.bounds()
    alpha = None
    if req.geometry:
        alpha = _shape_mask(arr.shape, req.geometry, idx4326.rio.transform())
        arr = np.where(alpha == 0, np.nan, arr)

    valid = arr[~np.isnan(arr)]
    if len(valid) == 0:
        raise HTTPException(status_code=502, detail="No valid pixels in area.")

    cmap, vmin, vmax = INDEX_STYLE[req.index]
    rgba = _colorize(arr, cmap, vmin, vmax, alpha)

    return IndexMapResponse(
        scene_id=scene.scene_id,
        date=scene.datetime.date().isoformat(),
        index=req.index,
        image_base64=_encode_png(rgba),
        bounds=[left, bottom, right, top],
        stats=IndexStats(
            index=req.index,
            mean=round(float(np.mean(valid)), 4),
            std=round(float(np.std(valid)), 4),
            min=round(float(np.min(valid)), 4),
            max=round(float(np.max(valid)), 4),
            pct_positive=round(float((valid > 0).mean() * 100), 2),
        ),
    )


def _masked_index_array(idx4326, geometry):
    """Apply a GeoJSON mask to a reprojected index DataArray. Returns np array."""
    from ...ingestion.stac_client import _shape_mask
    arr = idx4326.values
    if geometry:
        alpha = _shape_mask(arr.shape, geometry, idx4326.rio.transform())
        arr = np.where(alpha == 0, np.nan, arr)
    return arr


def _geotiff_response(da, filename: str):
    import tempfile
    from fastapi.responses import Response
    with tempfile.NamedTemporaryFile(suffix=".tif") as tmp:
        da.rio.to_raster(tmp.name, driver="GTiff", compress="DEFLATE")
        data = open(tmp.name, "rb").read()
    return Response(content=data, media_type="image/tiff",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/index-map/download")
async def index_map_download(req: IndexMapRequest):
    """Download the spectral index as an analysis-ready float32 GeoTIFF."""
    import asyncio

    scene = _scene_for_request(req)
    if scene is None:
        raise HTTPException(status_code=404, detail="No scenes found for criteria.")
    try:
        idx4326 = await asyncio.to_thread(
            _index_da_4326, scene, req.index, req.bbox.to_list(), req.resolution)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Index computation failed: {e}")

    arr = _masked_index_array(idx4326, req.geometry)
    idx4326 = idx4326.copy(data=arr).rio.write_nodata(np.nan)
    fname = f"ecosentinel_{req.index}_{scene.datetime.date().isoformat()}_{req.resolution}m.tif"
    return _geotiff_response(idx4326, fname)


@router.post("/change-map/download")
async def change_map_download(req: ChangeMapRequest):
    """Download the change (delta) raster as a float32 GeoTIFF."""
    import asyncio

    bbox = req.bbox.to_list()
    scene_b = _best_scene(bbox, req.date_before_start, req.date_before_end, req.max_cloud_cover)
    scene_a = _best_scene(bbox, req.date_after_start, req.date_after_end, req.max_cloud_cover)
    if scene_b is None or scene_a is None:
        raise HTTPException(status_code=404, detail="Not enough scenes for both periods.")
    try:
        idx_a = await asyncio.to_thread(_index_da_4326, scene_a, req.index, bbox, req.resolution)
        idx_b = await asyncio.to_thread(_index_da_4326, scene_b, req.index, bbox, req.resolution)
        idx_b = idx_b.rio.reproject_match(idx_a)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Change computation failed: {e}")

    delta = idx_a - idx_b
    delta = delta.rio.write_crs("EPSG:4326")
    arr = _masked_index_array(delta, req.geometry)
    delta = delta.copy(data=arr).rio.write_nodata(np.nan)
    fname = (f"ecosentinel_d{req.index}_{scene_b.datetime.date().isoformat()}"
             f"_to_{scene_a.datetime.date().isoformat()}.tif")
    return _geotiff_response(delta, fname)


@router.post("/timeseries")
async def timeseries(req: IndexMapRequest):
    """Zonal statistics time series: index stats over the AOI for every
    available date in the range. The classic remote-sensing workflow."""
    import asyncio

    key = cache_key("timeseries-v1", req.bbox.to_list(), req.geometry,
                    req.index, req.date_start, req.date_end, req.max_cloud_cover)
    cached = cache_get(key)
    if cached:
        return cached

    bbox = req.bbox.to_list()
    scenes = search_scenes(bbox=bbox, date_start=req.date_start, date_end=req.date_end,
                           max_cloud_cover=req.max_cloud_cover, max_items=200)
    if not scenes:
        raise HTTPException(status_code=404, detail="No scenes found in range.")

    # best (least cloudy) scene per date
    by_date: dict[str, object] = {}
    for s in scenes:
        d = s.datetime.date().isoformat()
        if d not in by_date or s.cloud_cover < by_date[d].cloud_cover:
            by_date[d] = s

    sem = asyncio.Semaphore(4)

    async def stat_row(date_str, scene):
        async with sem:
            try:
                idx4326 = await asyncio.to_thread(
                    _index_da_4326, scene, req.index, bbox, max(req.resolution, 60))
            except Exception:
                return None
        arr = _masked_index_array(idx4326, req.geometry)
        valid = arr[~np.isnan(arr)]
        if len(valid) == 0:
            return None
        return {
            "date": date_str,
            "scene_id": scene.scene_id,
            "cloud_cover": round(scene.cloud_cover, 1),
            "mean": round(float(np.mean(valid)), 4),
            "std": round(float(np.std(valid)), 4),
            "min": round(float(np.min(valid)), 4),
            "max": round(float(np.max(valid)), 4),
            "median": round(float(np.median(valid)), 4),
            "n_pixels": int(len(valid)),
        }

    results = await asyncio.gather(
        *[stat_row(d, s) for d, s in sorted(by_date.items())])
    rows = [r for r in results if r is not None]
    if not rows:
        raise HTTPException(status_code=502, detail="No usable observations.")

    payload = {"index": req.index, "rows": rows, "n_dates": len(rows)}
    cache_put(key, payload)
    return payload


@router.post("/change-map", response_model=ChangeMapResponse)
async def change_map(req: ChangeMapRequest):
    """Render a pixel-level change map between two periods, plus summary stats."""
    from ...ingestion.stac_client import _shape_mask
    from ...ml.change_detection import _classify_severity

    bbox = req.bbox.to_list()
    scene_b = _best_scene(bbox, req.date_before_start, req.date_before_end, req.max_cloud_cover)
    scene_a = _best_scene(bbox, req.date_after_start, req.date_after_end, req.max_cloud_cover)
    if scene_b is None or scene_a is None:
        raise HTTPException(status_code=404, detail="Not enough scenes for both periods.")

    try:
        idx_a = _index_da_4326(scene_a, req.index, bbox, req.resolution)
        idx_b = _index_da_4326(scene_b, req.index, bbox, req.resolution)
        idx_b = idx_b.rio.reproject_match(idx_a)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Change computation failed: {e}")

    delta = (idx_a - idx_b).values
    left, bottom, right, top = idx_a.rio.bounds()
    alpha = None
    if req.geometry:
        alpha = _shape_mask(delta.shape, req.geometry, idx_a.rio.transform())
        delta = np.where(alpha == 0, np.nan, delta)

    valid_mask = ~np.isnan(delta)
    n_valid = int(valid_mask.sum())
    if n_valid == 0:
        raise HTTPException(status_code=502, detail="No valid pixels in area.")

    threshold = 0.1
    pixel_km2 = (req.resolution ** 2) / 1e6
    loss = valid_mask & (delta < -threshold)
    gain = valid_mask & (delta > threshold)
    mean_change = float(np.nanmean(delta))

    rgba = _colorize(delta, "RdYlGn", -0.4, 0.4, alpha)

    return ChangeMapResponse(
        image_base64=_encode_png(rgba),
        bounds=[left, bottom, right, top],
        index=req.index,
        scene_before=scene_b.scene_id,
        scene_after=scene_a.scene_id,
        date_before=scene_b.datetime.date().isoformat(),
        date_after=scene_a.datetime.date().isoformat(),
        mean_change=round(mean_change, 4),
        pct_loss=round(float(loss.sum() / n_valid * 100), 2),
        pct_gain=round(float(gain.sum() / n_valid * 100), 2),
        area_loss_km2=round(float(loss.sum() * pixel_km2), 4),
        area_gain_km2=round(float(gain.sum() * pixel_km2), 4),
        severity=_classify_severity(abs(mean_change)),
    )


def _bucket_key(dt, interval: str, anchor) -> str:
    """Bucket label anchored to the user's start date.

    With anchor 2024-01-15: monthly buckets are Jan 15, Feb 15, Mar 15…
    With anchor on a Monday: weekly buckets all start on Mondays.
    The label IS the bucket's anchored start date.
    """
    from datetime import timedelta
    from dateutil.relativedelta import relativedelta

    d = dt.date()
    if interval == "day":
        return d.isoformat()
    if interval == "week":
        n = max((d - anchor).days // 7, 0)
        return (anchor + timedelta(days=7 * n)).isoformat()
    # month: same day-of-month as the anchor
    k = (d.year - anchor.year) * 12 + (d.month - anchor.month)
    candidate = anchor + relativedelta(months=k)
    if d < candidate:
        k -= 1
    return (anchor + relativedelta(months=max(k, 0))).isoformat()


@router.post("/naip-preview")
async def naip_preview(req: PreviewRequest):
    """1 m NAIP aerial imagery preview (US coverage only). scene_id is ignored."""
    import asyncio

    key = cache_key("naip-v2", req.bbox.to_list(), req.geometry)
    cached = cache_get(key)
    if cached:
        return cached

    bb = req.bbox.to_list()
    if (bb[2] - bb[0]) * (bb[3] - bb[1]) > 0.02:
        raise HTTPException(
            status_code=422,
            detail="Area too large for 1 m NAIP — zoom in (roughly a town-sized view).")
    try:
        img, bounds, capture_date = await asyncio.to_thread(
            load_naip_preview, bb, req.geometry)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"NAIP load failed: {e}")

    payload = {
        "image_base64": _encode_png(img),
        "bounds": bounds,
        "width": img.shape[1],
        "height": img.shape[0],
        "capture_date": capture_date,
        "source": "NAIP (1 m, USDA)",
    }
    cache_put(key, payload)
    return payload


from pydantic import BaseModel as _BaseModel, Field as _Field
from typing import Optional as _Optional
from ..schemas import BBoxRequest as _BBox


DEM_SOURCES = {
    "usgs1m": ("USGS 3DEP 1 m DEM", 1.0),
    "usgs3m": ("USGS NED 1/9 arc-second (~3 m)", 3.0),
    "usgs5m": ("USGS Alaska IFSAR 5 m", 5.0),
    "usgs10m": ("USGS NED 1/3 arc-second (~10 m)", 10.0),
    "usgs30m": ("USGS NED 1 arc-second (~30 m)", 30.0),
    "usgs60m": ("USGS Alaska 2 arc-second (~60 m)", 60.0),
    "3dep": ("USGS 3DEP lidar DTM (~1-2 m)", 2.0),
    "glo30": ("Copernicus GLO-30 DEM (30 m, global)", 30.0),
}


class DemRequest(_BaseModel):
    bbox: _BBox
    geometry: _Optional[dict] = None
    style: str = _Field("elevation", pattern="^(elevation|hillshade)$")
    source: str = _Field("glo30",
                         pattern="^(glo30|3dep|usgs1m|usgs3m|usgs5m|usgs10m|usgs30m|usgs60m)$")


@router.post("/dem")
async def dem_map(req: DemRequest):
    """Elevation map. source='3dep' = USGS lidar ~1-2 m (US); 'glo30' = global 30 m."""
    import asyncio

    style = req.style
    key = cache_key("dem-v2", req.bbox.to_list(), req.geometry, style, req.source)
    cached = cache_get(key)
    if cached:
        return cached

    try:
        dem_da = await asyncio.to_thread(
            load_dem, req.bbox.to_list(), req.geometry, source=req.source)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"DEM load failed: {e}")

    arr = dem_da.values
    left, bottom, right, top = dem_da.rio.bounds()
    valid = arr[~np.isnan(arr)]
    if len(valid) == 0:
        raise HTTPException(
            status_code=404,
            detail="No elevation data here in this product — fine USGS DEMs are "
                   "project-based with patchy footprints. Try another resolution "
                   "or the global 30 m source.")

    source_label, cellsize = DEM_SOURCES[req.source]
    if style == "hillshade":
        shaded = hillshade(arr, cellsize=cellsize)
        rgba = _colorize(shaded, "gray", 0, 1)
        rgba[..., 3] = np.where(np.isnan(arr), 0, 255).astype("uint8")
    else:
        rgba = _colorize(arr, "terrain", float(np.min(valid)), float(np.max(valid)))

    payload = {
        "image_base64": _encode_png(rgba),
        "bounds": [left, bottom, right, top],
        "style": style,
        "elevation_min_m": round(float(np.min(valid)), 1),
        "elevation_max_m": round(float(np.max(valid)), 1),
        "elevation_mean_m": round(float(np.mean(valid)), 1),
        "source": source_label,
    }
    cache_put(key, payload)
    return payload


class ElevationPointRequest(_BaseModel):
    lat: float = _Field(..., ge=-90, le=90)
    lon: float = _Field(..., ge=-180, le=180)
    source: str = _Field("usgs1m",
                         pattern="^(glo30|3dep|usgs1m|usgs3m|usgs5m|usgs10m|usgs30m|usgs60m)$")


@router.post("/elevation-point")
async def elevation_point(req: ElevationPointRequest):
    """Elevation at a single clicked point, in meters and feet."""
    import asyncio
    from ...ingestion.stac_client import sample_elevation

    key = cache_key("elev-pt", round(req.lat, 5), round(req.lon, 5), req.source)
    cached = cache_get(key)
    if cached:
        return cached

    val = await asyncio.to_thread(sample_elevation, req.lon, req.lat, req.source)
    if val is None and req.source != "glo30":
        # fall back to the global DEM so a click always answers
        val = await asyncio.to_thread(sample_elevation, req.lon, req.lat, "glo30")
        source_label = DEM_SOURCES["glo30"][0] + " (fallback)"
    else:
        source_label = DEM_SOURCES[req.source][0]

    if val is None:
        raise HTTPException(status_code=404, detail="No elevation data at this point.")

    payload = {
        "elevation_m": round(val, 1),
        "elevation_ft": round(val * 3.28084, 1),
        "lat": req.lat,
        "lon": req.lon,
        "source": source_label,
    }
    cache_put(key, payload)
    return payload


@router.post("/dem/download")
async def dem_download(req: DemRequest):
    """Download the DEM clipped to the bbox/shape as a GeoTIFF."""
    import asyncio
    import tempfile
    from fastapi.responses import Response

    try:
        dem_da = await asyncio.to_thread(
            load_dem, req.bbox.to_list(), req.geometry, source=req.source)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"DEM load failed: {e}")

    with tempfile.NamedTemporaryFile(suffix=".tif") as tmp:
        dem_da.rio.to_raster(tmp.name, driver="GTiff", compress="DEFLATE")
        data = open(tmp.name, "rb").read()
    return Response(
        content=data,
        media_type="image/tiff",
        headers={"Content-Disposition": 'attachment; filename="ecosentinel_dem.tif"'},
    )


@router.post("/download")
async def imagery_download(req: PreviewRequest):
    """Download the true-color mosaic for a scene's date as a GeoTIFF."""
    import asyncio
    import tempfile
    from fastapi.responses import Response
    from rasterio.transform import from_bounds
    import rioxarray  # noqa: F401 — registers the .rio accessor
    import xarray as xr_mod

    scene = get_scene_by_id(req.scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail=f"Scene '{req.scene_id}' not found.")
    try:
        tiles = search_scenes_window(scene, req.bbox.to_list(), days=7)
        tiles = select_covering_tiles(tiles, req.bbox.to_list(), max_tiles=10)
        img, bounds = await asyncio.to_thread(
            load_rgb_mosaic, tiles,
            bbox=req.bbox.to_list(), resolution=req.resolution, geometry=req.geometry)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Mosaic failed: {e}")

    h, w = img.shape[:2]
    west, south, east, north = bounds
    transform_obj = from_bounds(west, south, east, north, w, h)
    da = xr_mod.DataArray(
        np.moveaxis(img, -1, 0),  # (band, y, x)
        dims=("band", "y", "x"),
    )
    da = da.rio.write_crs("EPSG:4326").rio.write_transform(transform_obj)

    with tempfile.NamedTemporaryFile(suffix=".tif") as tmp:
        da.rio.to_raster(tmp.name, driver="GTiff", compress="DEFLATE")
        data = open(tmp.name, "rb").read()
    fname = f"ecosentinel_{scene.datetime.date().isoformat()}_{req.resolution}m.tif"
    return Response(
        content=data,
        media_type="image/tiff",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/timelapse", response_model=TimelapseResponse)
async def timelapse(req: TimelapseRequest):
    """Build a time-lapse of an area between two dates.

    One frame per `interval` (day / week / month). Each frame is a
    full-coverage mosaic of the least-cloudy tiles in that period,
    clipped to the bbox/shape.
    """
    scenes = search_scenes(
        bbox=req.bbox.to_list(),
        date_start=req.date_start,
        date_end=req.date_end,
        max_cloud_cover=req.max_cloud_cover,
        max_items=500,
    )
    if not scenes:
        raise HTTPException(status_code=404, detail="No scenes found in range.")

    from datetime import date as date_cls
    anchor = date_cls.fromisoformat(req.date_start)
    by_bucket: dict[str, list] = {}
    for s in scenes:
        by_bucket.setdefault(_bucket_key(s.datetime, req.interval, anchor), []).append(s)
    buckets = sorted(by_bucket)
    n_available = len(buckets)

    if len(buckets) > req.max_frames:
        idx = np.linspace(0, len(buckets) - 1, req.max_frames).round().astype(int)
        buckets = [buckets[i] for i in sorted(set(idx.tolist()))]

    import asyncio

    bbox = req.bbox.to_list()
    sem = asyncio.Semaphore(3)  # 3 frames in flight; each loads tiles in parallel

    async def build_frame(b: str):
        # least-cloudy tiles first, trimmed to the minimal covering set
        tiles = sorted(by_bucket[b], key=lambda t: t.cloud_cover)
        tiles = select_covering_tiles(tiles, bbox, max_tiles=8)
        key = cache_key("tlframe", b, [t.scene_id for t in tiles],
                        bbox, req.resolution, req.geometry)
        cached = cache_get(key)
        if cached:
            return TimelapseFrame(**cached)
        async with sem:
            try:
                img, bounds = await asyncio.to_thread(
                    load_rgb_mosaic, tiles,
                    bbox=bbox, resolution=req.resolution, geometry=req.geometry,
                )
            except Exception:
                return None
        payload = dict(
            date=b,
            image_base64=_encode_png(img),
            bounds=bounds,
            n_tiles=len(tiles),
            cloud_cover=round(sum(t.cloud_cover for t in tiles) / len(tiles), 1),
        )
        cache_put(key, payload)
        return TimelapseFrame(**payload)

    results = await asyncio.gather(*[build_frame(b) for b in buckets])
    frames = [f for f in results if f is not None]

    if not frames:
        raise HTTPException(status_code=502, detail="No frames could be rendered.")
    return TimelapseResponse(frames=frames, n_dates_available=n_available)


@router.post("/indices", response_model=AnalysisResponse)
async def compute_indices(req: AnalysisRequest):
    """Compute spectral indices for the best scene in the date range."""
    scenes = search_scenes(
        bbox=req.bbox.to_list(),
        date_start=req.date_start,
        date_end=req.date_end,
        max_cloud_cover=req.max_cloud_cover,
        max_items=1,
    )
    if not scenes:
        raise HTTPException(status_code=404, detail="No scenes found for criteria.")

    scene = scenes[0]
    bands_needed = _bands_for_indices(req.indices)
    try:
        ds = load_bands(scene, bands=bands_needed, bbox=req.bbox.to_list(), resolution=60)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Band load failed: {e}")

    all_indices = compute_all(ds)
    stats = []
    for name in req.indices:
        if name not in all_indices:
            continue
        arr = all_indices[name].values
        valid = arr[~np.isnan(arr)]
        if len(valid) == 0:
            continue
        stats.append(IndexStats(
            index=name,
            mean=round(float(np.mean(valid)), 4),
            std=round(float(np.std(valid)), 4),
            min=round(float(np.min(valid)), 4),
            max=round(float(np.max(valid)), 4),
            pct_positive=round(float((valid > 0).mean() * 100), 2),
        ))

    return AnalysisResponse(
        scene_id=scene.scene_id,
        datetime=scene.datetime.isoformat(),
        bbox=scene.bbox,
        indices=stats,
    )


@router.post("/change", response_model=ChangeResponse)
async def change_detection(req: ChangeDetectionRequest):
    """Detect vegetation/land change between two time windows."""
    before_scenes = search_scenes(
        bbox=req.bbox.to_list(),
        date_start=req.date_before_start,
        date_end=req.date_before_end,
        max_cloud_cover=req.max_cloud_cover,
        max_items=1,
    )
    after_scenes = search_scenes(
        bbox=req.bbox.to_list(),
        date_start=req.date_after_start,
        date_end=req.date_after_end,
        max_cloud_cover=req.max_cloud_cover,
        max_items=1,
    )
    if not before_scenes or not after_scenes:
        raise HTTPException(status_code=404, detail="Not enough scenes for both periods.")

    bands = _bands_for_index(req.index)
    ds_before = load_bands(before_scenes[0], bands=bands, bbox=req.bbox.to_list(), resolution=60)
    ds_after = load_bands(after_scenes[0], bands=bands, bbox=req.bbox.to_list(), resolution=60)

    result = detect_change(ds_before, ds_after, index=req.index)
    return ChangeResponse(
        index=result.index_name,
        scene_before=result.scene_id_before,
        scene_after=result.scene_id_after,
        mean_change=round(result.mean_change, 4),
        std_change=round(result.std_change, 4),
        pct_loss=round(result.pct_significant_loss, 2),
        pct_gain=round(result.pct_significant_gain, 2),
        area_loss_km2=round(result.area_loss_km2, 4),
        area_gain_km2=round(result.area_gain_km2, 4),
        severity=result.severity,
    )


@router.post("/carbon", response_model=CarbonResponse)
async def carbon_stocks(req: ChangeDetectionRequest):
    """Estimate and compare carbon stocks between two time periods."""
    before_scenes = search_scenes(
        bbox=req.bbox.to_list(),
        date_start=req.date_before_start,
        date_end=req.date_before_end,
        max_cloud_cover=req.max_cloud_cover,
        max_items=1,
    )
    after_scenes = search_scenes(
        bbox=req.bbox.to_list(),
        date_start=req.date_after_start,
        date_end=req.date_after_end,
        max_cloud_cover=req.max_cloud_cover,
        max_items=1,
    )
    if not before_scenes or not after_scenes:
        raise HTTPException(status_code=404, detail="Not enough scenes.")

    ds_before = load_bands(before_scenes[0], bands=["nir", "red", "blue"], bbox=req.bbox.to_list(), resolution=60)
    ds_after = load_bands(after_scenes[0], bands=["nir", "red", "blue"], bbox=req.bbox.to_list(), resolution=60)

    result = carbon_sequestration_delta(ds_before, ds_after)
    return CarbonResponse(
        scene_before=before_scenes[0].scene_id,
        scene_after=after_scenes[0].scene_id,
        **result,
    )


def _bands_for_indices(indices: list[str]) -> list[str]:
    needed = set()
    for idx in indices:
        needed.update(_bands_for_index(idx))
    return list(needed)


def _bands_for_index(index: str) -> list[str]:
    mapping = {
        "ndvi": ["nir", "red"],
        "ndwi": ["green", "nir"],
        "evi": ["nir", "red", "blue"],
        "nbr": ["nir", "swir22"],
        "mndwi": ["green", "swir16"],
        "savi": ["nir", "red"],
    }
    return mapping.get(index, ["nir", "red"])
