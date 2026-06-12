"""Search and load Sentinel-2 L2A scenes from Element84 Earth Search (free, no auth)."""
from __future__ import annotations

import os

# DEM/NAIP assets live on public S3 buckets with s3:// hrefs — tell GDAL to
# read them anonymously instead of looking for AWS credentials.
os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np
import rioxarray
import xarray as xr
from pystac_client import Client
from shapely.geometry import box, mapping, shape

from ..config import settings
from ..database import save_scene

STAC_URL = settings.stac_url
COLLECTION = "sentinel-2-l2a"

BAND_MAP = {
    "blue": "blue",
    "green": "green",
    "red": "red",
    "nir": "nir",
    "swir16": "swir16",
    "swir22": "swir22",
    "scl": "scl",
}


@dataclass
class Scene:
    scene_id: str
    datetime: datetime
    cloud_cover: float
    bbox: list[float]
    assets: dict
    stac_item: object


def search_scenes(
    bbox: list[float],
    date_start: str,
    date_end: str,
    max_cloud_cover: float = 20.0,
    max_items: int = 10,
    collection: str = COLLECTION,
) -> list[Scene]:
    """Search STAC for Sentinel-2 scenes over a bounding box."""
    catalog = Client.open(STAC_URL)
    results = catalog.search(
        collections=[collection],
        bbox=bbox,
        datetime=f"{date_start}/{date_end}",
        query={"eo:cloud_cover": {"lte": max_cloud_cover}},
        max_items=max_items,
    )
    items = sorted(results.items(), key=lambda i: i.datetime, reverse=True)
    scenes = []
    for item in items:
        scenes.append(Scene(
            scene_id=item.id,
            datetime=item.datetime,
            cloud_cover=item.properties.get("eo:cloud_cover", 0.0),
            bbox=list(item.bbox),
            assets=item.assets,
            stac_item=item,
        ))
        save_scene(
            scene_id=item.id,
            collection=collection,
            datetime_str=item.datetime.isoformat(),
            bbox=list(item.bbox),
            cloud_cover=item.properties.get("eo:cloud_cover", 0.0),
            stac_url=item.get_self_href() or "",
        )
    return scenes


def get_scene_by_id(scene_id: str, collection: str = COLLECTION) -> Optional[Scene]:
    """Fetch a single scene by its STAC item id."""
    catalog = Client.open(STAC_URL)
    results = catalog.search(collections=[collection], ids=[scene_id], max_items=1)
    items = list(results.items())
    if not items:
        return None
    item = items[0]
    return Scene(
        scene_id=item.id,
        datetime=item.datetime,
        cloud_cover=item.properties.get("eo:cloud_cover", 0.0),
        bbox=list(item.bbox),
        assets=item.assets,
        stac_item=item,
    )


def load_bands(
    scene: Scene,
    bands: list[str] | None = None,
    bbox: list[float] | None = None,
    resolution: int = 10,
) -> xr.Dataset:
    """Load raster bands from a scene as an xarray Dataset via COG HTTP range requests.

    Handles two Sentinel-2 subtleties:
    - Bands have different native resolutions (10 m vs 20 m SWIR) — all bands
      are resampled onto a common grid so cross-band math works.
    - Processing baseline >= 04.00 stores BOA reflectance with a +1000 offset;
      it is subtracted unless the provider already applied it.
    """
    if bands is None:
        bands = ["blue", "green", "red", "nir"]

    props = getattr(scene.stac_item, "properties", None) or {}
    offset_applied = props.get("earthsearch:boa_offset_applied", False)
    baseline = str(props.get("s2:processing_baseline", "0"))
    boa_offset = 1000.0 if (not offset_applied and baseline >= "04.00") else 0.0

    clip_geom = mapping(box(*bbox)) if bbox else None

    arrays: dict[str, xr.DataArray] = {}
    for band in bands:
        if band not in scene.assets:
            continue
        href = scene.assets[band].href
        da = rioxarray.open_rasterio(href, overview_level=_overview_for_res(resolution))
        da = da.squeeze("band", drop=True)
        da = da.astype("float32")
        da = da.where(da != da.attrs.get("_FillValue", 0), other=np.nan)
        if clip_geom:
            da = da.rio.clip([clip_geom], crs="EPSG:4326", from_disk=True)
        arrays[band] = da

    if not arrays:
        raise ValueError(f"None of the requested bands {bands} exist in scene assets.")

    # Align mixed-resolution bands (e.g. 10 m nir vs 20 m swir) onto one grid
    ref = arrays[next(iter(arrays))]
    for name in list(arrays):
        if arrays[name].shape != ref.shape:
            matched = arrays[name].rio.reproject_match(ref)
            arrays[name] = matched.assign_coords(x=ref.x, y=ref.y)

    for name in arrays:
        arrays[name] = ((arrays[name] - boa_offset) / 10000.0).clip(min=0.0)

    ds = xr.Dataset(arrays)
    ds.attrs["scene_id"] = scene.scene_id
    ds.attrs["datetime"] = scene.datetime.isoformat()
    return ds


def load_rgb_preview(
    scene: Scene,
    bbox: list[float] | None = None,
    resolution: int = 60,
    geometry: dict | None = None,
) -> tuple[np.ndarray, list[float]]:
    """Load a true-color RGB(A) preview.

    Returns (image, bounds) where bounds is the image's actual footprint
    [west, south, east, north] in EPSG:4326, correctly georeferenced.

    If `geometry` (a GeoJSON geometry dict) is given, the image is clipped to
    that exact shape: pixels outside it get alpha=0 (fully transparent), and
    the returned array is uint8 (h, w, 4). Otherwise clips to bbox and
    returns uint8 (h, w, 3).

    Uses the pre-rendered 'visual' (TCI) asset when available — one COG request,
    already color-stretched. Falls back to a percentile-stretched R/G/B composite.
    """
    from rasterio.features import geometry_mask

    clip_shapes = [geometry] if geometry else ([mapping(box(*bbox))] if bbox else None)

    if "visual" in scene.assets:
        href = scene.assets["visual"].href
        da = rioxarray.open_rasterio(href, overview_level=_overview_for_res(resolution))
        if clip_shapes:
            da = da.rio.clip(clip_shapes, crs="EPSG:4326", from_disk=True, all_touched=True)
        da = da.rio.reproject("EPSG:4326")
        left, bottom, right, top = da.rio.bounds()
        img = da.transpose("y", "x", "band").values[:, :, :3].astype("uint8")
        if geometry:
            img = _add_shape_alpha(img, geometry, da.rio.transform())
        return img, [left, bottom, right, top]

    clip_bbox = bbox or scene.bbox
    ds = load_bands(scene, bands=["red", "green", "blue"], bbox=clip_bbox, resolution=resolution)
    red4326 = ds["red"].rio.reproject("EPSG:4326")
    left, bottom, right, top = red4326.rio.bounds()
    stack = np.dstack([ds["red"].values, ds["green"].values, ds["blue"].values])
    lo, hi = np.nanpercentile(stack, [2, 98])
    stretched = np.clip((stack - lo) / max(hi - lo, 1e-9), 0, 1)
    img = (np.nan_to_num(stretched) * 255).astype("uint8")
    if geometry:
        r = red4326
        h, w = img.shape[:2]
        # resize mask grid to the unprojected stack if shapes differ
        if (r.shape[0], r.shape[1]) == (h, w):
            img = _add_shape_alpha(img, geometry, r.rio.transform())
    return img, [left, bottom, right, top]


def search_scenes_window(
    scene: Scene,
    bbox: list[float],
    days: int = 7,
    max_items: int = 50,
) -> list[Scene]:
    """Find all tiles within ±days of `scene`'s date that intersect the bbox.

    A single Sentinel-2 tile is ~110 km wide AND adjacent orbits are captured
    on different days — full coverage of a wide view requires mosaicking
    across a small date window, not just one day. Tiles are ordered so the
    mosaic prefers pixels closest to the target date, then least cloudy.
    """
    from datetime import timedelta

    d = scene.datetime.date()
    start = (d - timedelta(days=days)).isoformat()
    end = (d + timedelta(days=days)).isoformat()
    tiles = search_scenes(bbox, start, end, max_cloud_cover=100.0, max_items=max_items)
    tiles.sort(key=lambda t: (abs((t.datetime.date() - d).days), t.cloud_cover))
    return tiles or [scene]


def select_covering_tiles(
    scenes: list[Scene],
    bbox: list[float],
    max_tiles: int = 10,
    coverage_target: float = 0.995,
) -> list[Scene]:
    """Greedily pick the fewest tiles (in given priority order) that cover the bbox.

    Skips tiles that add no meaningful new area — a weekly bucket may hold 12
    tiles but 3 usually suffice for full coverage. Huge speedup for mosaics.
    """
    target = box(*bbox)
    if target.area <= 0:
        return scenes[:1]
    covered = None
    chosen = []
    for s in scenes:
        footprint = box(*s.bbox).intersection(target)
        if footprint.is_empty:
            continue
        gain = footprint.area if covered is None else footprint.difference(covered).area
        if gain < target.area * 0.005:
            continue  # adds nothing new
        chosen.append(s)
        covered = footprint if covered is None else covered.union(footprint)
        if covered.area >= target.area * coverage_target or len(chosen) >= max_tiles:
            break
    return chosen or scenes[:1]


def load_rgb_mosaic(
    scenes: list[Scene],
    bbox: list[float] | None = None,
    resolution: int = 60,
    geometry: dict | None = None,
) -> tuple[np.ndarray, list[float]]:
    """Mosaic multiple tiles into one full-coverage RGBA preview.

    Tiles are fetched in parallel. Declares 0 as nodata before merging so a
    tile's black swath-edge wedge never overwrites real data from another
    tile. Output is always RGBA: pixels with no data in ANY tile get alpha=0
    instead of showing black.

    Same return contract as load_rgb_preview: (image, [west, south, east, north]).
    """
    from concurrent.futures import ThreadPoolExecutor
    from rioxarray.merge import merge_arrays

    clip_shapes = [mapping(box(*bbox))] if bbox else None

    def _load_tile(s: Scene):
        if "visual" not in s.assets:
            return None
        try:
            da = rioxarray.open_rasterio(
                s.assets["visual"].href,
                overview_level=_overview_for_res(resolution),
            )
            da = da.rio.write_nodata(0)
            if clip_shapes:
                da = da.rio.clip(clip_shapes, crs="EPSG:4326",
                                 from_disk=True, all_touched=True)
            return da.rio.reproject("EPSG:4326")
        except Exception:
            return None  # tile doesn't intersect the bbox — skip

    with ThreadPoolExecutor(max_workers=6) as ex:
        das = [d for d in ex.map(_load_tile, scenes) if d is not None]

    if not das:
        raise ValueError("No tiles intersect the requested area.")

    merged = merge_arrays(das, nodata=0) if len(das) > 1 else das[0]
    left, bottom, right, top = merged.rio.bounds()
    img = merged.transpose("y", "x", "band").values[:, :, :3].astype("uint8")

    # Transparent where there is no data at all (swath edges, missing tiles)
    valid = img.max(axis=2) > 0
    alpha = (valid.astype("uint8")) * 255
    img = np.dstack([img, alpha])

    if geometry:
        inside_alpha = _shape_mask(img.shape[:2], geometry, merged.rio.transform())
        img[:, :, 3] = np.minimum(img[:, :, 3], inside_alpha)
    return img, [left, bottom, right, top]


def _shape_mask(shape: tuple, geometry: dict, transform) -> np.ndarray:
    """255 inside the GeoJSON shape, 0 outside."""
    from rasterio.features import geometry_mask

    inside = geometry_mask([geometry], out_shape=shape, transform=transform,
                           invert=True, all_touched=True)
    return inside.astype("uint8") * 255


PC_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"

_pc_token_cache: dict = {}


def _pc_token(collection: str) -> str:
    """Fetch (and cache) an anonymous SAS token for a Planetary Computer collection."""
    import time
    import httpx

    entry = _pc_token_cache.get(collection)
    if entry and entry["expires"] > time.time() + 60:
        return entry["token"]
    resp = httpx.get(
        f"https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}",
        timeout=20,
    )
    resp.raise_for_status()
    token = resp.json()["token"]
    _pc_token_cache[collection] = {"token": token, "expires": time.time() + 3000}
    return token


def load_naip_preview(
    bbox: list[float],
    geometry: dict | None = None,
    max_tiles: int = 6,
) -> tuple[np.ndarray, list[float], str]:
    """Load 1 m NAIP aerial imagery (US only) mosaicked over the bbox.

    Returns (rgba_image, bounds, capture_date). Raises ValueError outside
    NAIP coverage (NAIP is a US-only aerial program).
    """
    from concurrent.futures import ThreadPoolExecutor
    from rioxarray.merge import merge_arrays

    # NAIP's AWS bucket is requester-pays; Microsoft Planetary Computer hosts
    # the same data free behind short-lived anonymous SAS tokens.
    catalog = Client.open(PC_STAC_URL)
    results = catalog.search(collections=["naip"], bbox=bbox, max_items=20)
    items = sorted(results.items(), key=lambda i: i.datetime, reverse=True)
    if not items:
        raise ValueError("No NAIP coverage here — NAIP is US-only aerial imagery.")

    token = _pc_token("naip")

    # newest first, trimmed to a covering set
    scenes = [Scene(i.id, i.datetime, 0.0, list(i.bbox), i.assets, i) for i in items]
    scenes = select_covering_tiles(scenes, bbox, max_tiles=max_tiles)
    capture_date = scenes[0].datetime.date().isoformat()

    # Stream native 0.6 m pixels for small views; only fall back to COG
    # overviews when the area would exceed ~2500 px across.
    lat_mid = (bbox[1] + bbox[3]) / 2
    span_m = (bbox[2] - bbox[0]) * 111_320 * max(np.cos(np.radians(lat_mid)), 0.2)
    native_px = span_m / 0.6
    if native_px <= 2500:
        overview = -1  # full native sharpness
    else:
        overview = int(np.clip(np.ceil(np.log2(native_px / 2500)) - 1, 0, 4))

    clip_shapes = [mapping(box(*bbox))]

    def _load(s: Scene):
        try:
            kwargs = {} if overview < 0 else {"overview_level": overview}
            da = rioxarray.open_rasterio(f"{s.assets['image'].href}?{token}", **kwargs)
            da = da.rio.write_nodata(0)
            da = da.rio.clip(clip_shapes, crs="EPSG:4326", from_disk=True, all_touched=True)
            return da.rio.reproject("EPSG:4326")
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        das = [d for d in ex.map(_load, scenes) if d is not None]
    if not das:
        raise ValueError("NAIP tiles could not be loaded for this area.")

    merged = merge_arrays(das, nodata=0) if len(das) > 1 else das[0]
    left, bottom, right, top = merged.rio.bounds()
    img = merged.transpose("y", "x", "band").values[:, :, :3].astype("uint8")

    valid = img.max(axis=2) > 0
    alpha = valid.astype("uint8") * 255
    img = np.dstack([img, alpha])
    if geometry:
        inside = _shape_mask(img.shape[:2], geometry, merged.rio.transform())
        img[:, :, 3] = np.minimum(img[:, :, 3], inside)
    return img, [left, bottom, right, top], capture_date


# USGS The National Map datasets: source key -> (TNM dataset name, native res m)
TNM_DATASETS = {
    "usgs1m": ("Digital Elevation Model (DEM) 1 meter", 1.0),
    "usgs3m": ("National Elevation Dataset (NED) 1/9 arc-second", 3.0),
    "usgs5m": ("Alaska IFSAR 5 meter DEM", 5.0),
    "usgs10m": ("National Elevation Dataset (NED) 1/3 arc-second", 10.0),
    "usgs30m": ("National Elevation Dataset (NED) 1 arc-second", 30.0),
    "usgs60m": ("National Elevation Dataset (NED) Alaska 2 arc-second", 60.0),
}


def _tnm_dem_hrefs(bbox: list[float], dataset: str, max_items: int = 10) -> list[str]:
    """Find streamable USGS DEM tile URLs via The National Map API."""
    import time
    import httpx

    items = None
    last_err = None
    for attempt in range(3):  # TNM is flaky under load — retry with backoff
        try:
            resp = httpx.get(
                "https://tnmaccess.nationalmap.gov/api/v1/products",
                params={
                    "datasets": dataset,
                    "bbox": ",".join(str(round(v, 6)) for v in bbox),
                    "max": 40,
                    "outputFormat": "JSON",
                },
                timeout=40,
            )
            resp.raise_for_status()
            items = resp.json().get("items", [])
            break
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    if items is None:
        raise ValueError(f"USGS National Map API unavailable right now ({last_err}) — try again.")

    # current products before historical; dedupe by tile title
    items.sort(key=lambda it: "historical" in (it.get("downloadURL") or ""))
    hrefs, seen = [], set()
    for it in items:
        url = it.get("downloadURL") or ""
        title = (it.get("title") or url)[:80]
        if not url or title in seen:
            continue
        seen.add(title)
        low = url.lower()
        if low.endswith((".tif", ".tiff")):
            hrefs.append(url)
        elif low.endswith(".zip"):
            # NED 1/9 ships zipped .img files — GDAL streams them via vsizip
            stem = url.rsplit("/", 1)[-1][:-4]
            hrefs.append(f"/vsizip//vsicurl/{url}/{stem}.img")
        if len(hrefs) >= max_items:
            break
    return hrefs


def load_dem(
    bbox: list[float],
    geometry: dict | None = None,
    max_tiles: int = 8,
    source: str = "glo30",
):
    """Load a DEM mosaicked over the bbox.

    source="3dep": USGS 3DEP lidar DTM (~1-2 m, US coverage only) via
    Planetary Computer — the same data EarthExplorer distributes, but as
    streamable COGs with no login.
    source="glo30": Copernicus GLO-30 (30 m, global).

    Returns an xarray DataArray (meters, EPSG:4326, NaN outside data/shape).
    """
    from concurrent.futures import ThreadPoolExecutor
    from rioxarray.merge import merge_arrays

    if source in TNM_DATASETS:
        dataset, native_res = TNM_DATASETS[source]
        # USGS tiles carry overview pyramids, so large views auto-downsample;
        # the real limit is tile COUNT (1 m tiles are 10 km wide).
        hrefs = _tnm_dem_hrefs(bbox, dataset, max_items=24)
        if not hrefs:
            raise ValueError(
                f"No USGS '{dataset}' coverage here — this product is US-only "
                "and project-based. Try a coarser USGS resolution or the "
                "global 30 m source.")
        lat_mid = (bbox[1] + bbox[3]) / 2
        span_m = (bbox[2] - bbox[0]) * 111_320 * max(np.cos(np.radians(lat_mid)), 0.2)
        if native_res <= 3 and span_m > 45_000:
            raise ValueError(
                "View wider than ~45 km needs too many fine-resolution tiles — "
                "zoom in, or pick the 10 m / 30 m USGS source for big areas.")
    elif source == "3dep":
        catalog = Client.open(PC_STAC_URL)
        items = list(catalog.search(collections=["3dep-lidar-dtm"],
                                    bbox=bbox, max_items=30).items())
        if not items:
            raise ValueError(
                "No USGS 3DEP lidar coverage here (US-only, project-based) — "
                "switch to the global 30 m source.")
        token = _pc_token("3dep-lidar-dtm")
        scenes = [Scene(i.id, i.datetime, 0.0, list(i.bbox), i.assets, i) for i in items]
        scenes = select_covering_tiles(scenes, bbox, max_tiles=max_tiles)
        hrefs = [f"{s.assets['data'].href}?{token}" for s in scenes]
        native_res = 2.0
    else:
        catalog = Client.open(STAC_URL)
        items = list(catalog.search(collections=["cop-dem-glo-30"],
                                    bbox=bbox, max_items=max_tiles).items())
        if not items:
            raise ValueError("No DEM tiles found for this area.")
        hrefs = [i.assets["data"].href for i in items]
        native_res = 30.0

    # pick a COG overview so output stays ~1500-2500 px across
    lat_mid = (bbox[1] + bbox[3]) / 2
    span_m = (bbox[2] - bbox[0]) * 111_320 * max(np.cos(np.radians(lat_mid)), 0.2)
    native_px = span_m / native_res
    overview = -1 if native_px <= 2500 else int(np.clip(np.ceil(np.log2(native_px / 2000)) - 1, 0, 4))

    clip_shapes = [mapping(box(*bbox))]

    def _load(href):
        # USGS staged TIFFs often lack overviews — fall back to native reads
        attempts = [{}] if overview < 0 else [{"overview_level": overview}, {}]
        for kwargs in attempts:
            try:
                da = rioxarray.open_rasterio(href, **kwargs)
                da = da.rio.clip(clip_shapes, crs="EPSG:4326",
                                 from_disk=True, all_touched=True)
                return da.rio.reproject("EPSG:4326")
            except Exception:
                continue
        return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        das = [d for d in ex.map(_load, hrefs) if d is not None]
    if not das:
        raise ValueError("DEM tiles could not be loaded for this area.")

    merged = merge_arrays(das) if len(das) > 1 else das[0]
    merged = merged.squeeze("band", drop=True).astype("float32")
    merged = merged.where(merged > -1000)  # mask ocean/void fill values

    if geometry:
        from rasterio.features import geometry_mask
        inside = geometry_mask([geometry], out_shape=merged.shape,
                               transform=merged.rio.transform(),
                               invert=True, all_touched=True)
        merged = merged.where(inside)
    return merged


def sample_elevation(lon: float, lat: float, source: str = "usgs1m") -> float | None:
    """Sample the elevation (meters) at a single point from the chosen DEM source."""
    import rasterio
    from rasterio.warp import transform as warp_transform

    eps = 0.001
    bbox = [lon - eps, lat - eps, lon + eps, lat + eps]

    if source in TNM_DATASETS:
        hrefs = _tnm_dem_hrefs(bbox, TNM_DATASETS[source][0], max_items=4)
    elif source == "3dep":
        catalog = Client.open(PC_STAC_URL)
        items = list(catalog.search(collections=["3dep-lidar-dtm"],
                                    bbox=bbox, max_items=4).items())
        token = _pc_token("3dep-lidar-dtm") if items else ""
        hrefs = [f"{i.assets['data'].href}?{token}" for i in items]
    else:
        catalog = Client.open(STAC_URL)
        items = list(catalog.search(collections=["cop-dem-glo-30"],
                                    bbox=bbox, max_items=2).items())
        hrefs = [i.assets["data"].href for i in items]

    for href in hrefs:
        try:
            with rasterio.open(href) as src:
                xs, ys = warp_transform("EPSG:4326", src.crs, [lon], [lat])
                val = float(next(src.sample([(xs[0], ys[0])]))[0])
                if val > -1000 and not np.isnan(val):
                    return val
        except Exception:
            continue
    return None


def hillshade(dem: np.ndarray, azimuth: float = 315.0, altitude: float = 45.0,
              cellsize: float = 30.0) -> np.ndarray:
    """Classic Horn hillshade from a DEM array. Returns float [0, 1]."""
    az = np.radians(360.0 - azimuth + 90.0)
    alt = np.radians(altitude)
    dy, dx = np.gradient(np.nan_to_num(dem, nan=0.0), cellsize)
    slope = np.pi / 2.0 - np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    shaded = (np.sin(alt) * np.sin(slope)
              + np.cos(alt) * np.cos(slope) * np.cos(az - aspect))
    return np.clip(shaded, 0, 1)


def _add_shape_alpha(img: np.ndarray, geometry: dict, transform) -> np.ndarray:
    """Append an alpha channel: opaque inside the GeoJSON shape, transparent outside."""
    from rasterio.features import geometry_mask

    inside = geometry_mask(
        [geometry],
        out_shape=img.shape[:2],
        transform=transform,
        invert=True,
        all_touched=True,
    )
    alpha = (inside.astype("uint8")) * 255
    return np.dstack([img, alpha])


def _overview_for_res(resolution: int) -> int:
    """Pick the closest COG overview level for the desired resolution."""
    # Sentinel-2 native: 10m (level 0), overviews: 20m (1), 60m (2), 120m (3)
    if resolution <= 10:
        return 0
    elif resolution <= 20:
        return 1
    elif resolution <= 60:
        return 2
    return 3
