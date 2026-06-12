from __future__ import annotations
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class BBoxRequest(BaseModel):
    west: float = Field(..., ge=-180, le=180)
    south: float = Field(..., ge=-90, le=90)
    east: float = Field(..., ge=-180, le=180)
    north: float = Field(..., ge=-90, le=90)

    def to_list(self) -> list[float]:
        return [self.west, self.south, self.east, self.north]


class SceneSearchRequest(BaseModel):
    bbox: BBoxRequest
    date_start: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    date_end: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    max_cloud_cover: float = Field(20.0, ge=0, le=100)
    max_items: int = Field(5, ge=1, le=200)


class AnalysisRequest(BaseModel):
    bbox: BBoxRequest
    date_start: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    date_end: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    indices: list[str] = Field(default=["ndvi", "ndwi"])
    max_cloud_cover: float = Field(20.0, ge=0, le=100)


class ChangeDetectionRequest(BaseModel):
    bbox: BBoxRequest
    date_before_start: str
    date_before_end: str
    date_after_start: str
    date_after_end: str
    index: str = Field("ndvi", pattern="^(ndvi|ndwi|nbr)$")
    max_cloud_cover: float = Field(20.0, ge=0, le=100)


class SceneResponse(BaseModel):
    scene_id: str
    datetime: str
    cloud_cover: float
    bbox: list[float]


class IndexStats(BaseModel):
    index: str
    mean: float
    std: float
    min: float
    max: float
    pct_positive: float


class AnalysisResponse(BaseModel):
    scene_id: str
    datetime: str
    bbox: list[float]
    indices: list[IndexStats]


class ChangeResponse(BaseModel):
    index: str
    scene_before: str
    scene_after: str
    mean_change: float
    std_change: float
    pct_loss: float
    pct_gain: float
    area_loss_km2: float
    area_gain_km2: float
    severity: str


class PreviewRequest(BaseModel):
    scene_id: str
    bbox: BBoxRequest
    resolution: int = Field(60, description="10, 20, 60, or 120 meters")
    geometry: Optional[dict] = Field(
        None,
        description="GeoJSON geometry (Polygon). When given, imagery is clipped "
                    "to this exact shape with transparency outside it.",
    )


class PreviewResponse(BaseModel):
    scene_id: str
    image_base64: str
    bounds: list[float]  # [west, south, east, north] EPSG:4326
    width: int
    height: int


class TimelapseRequest(BaseModel):
    bbox: BBoxRequest
    date_start: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    date_end: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    resolution: int = Field(120, description="10, 20, 60, or 120 meters")
    max_cloud_cover: float = Field(30.0, ge=0, le=100)
    interval: str = Field("month", pattern="^(day|week|month)$",
                          description="One frame per day, week, or month")
    max_frames: int = Field(60, ge=2, le=120)
    geometry: Optional[dict] = None


class TimelapseFrame(BaseModel):
    date: str
    image_base64: str
    bounds: list[float]
    n_tiles: int
    cloud_cover: float


class TimelapseResponse(BaseModel):
    frames: list[TimelapseFrame]
    n_dates_available: int


class IndexMapRequest(BaseModel):
    bbox: BBoxRequest
    date_start: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    date_end: str = Field(..., pattern=r"\d{4}-\d{2}-\d{2}")
    index: str = Field("ndvi", pattern="^(ndvi|ndwi|evi|savi|nbr|mndwi)$")
    resolution: int = 60
    max_cloud_cover: float = Field(20.0, ge=0, le=100)
    geometry: Optional[dict] = None
    scene_id: Optional[str] = Field(
        None, description="Use this exact scene instead of auto-picking the clearest")


class IndexMapResponse(BaseModel):
    scene_id: str
    date: str
    index: str
    image_base64: str
    bounds: list[float]
    stats: IndexStats


class ChangeMapRequest(BaseModel):
    bbox: BBoxRequest
    date_before_start: str
    date_before_end: str
    date_after_start: str
    date_after_end: str
    index: str = Field("ndvi", pattern="^(ndvi|ndwi|nbr)$")
    resolution: int = 60
    max_cloud_cover: float = Field(20.0, ge=0, le=100)
    geometry: Optional[dict] = None


class ChangeMapResponse(BaseModel):
    image_base64: str
    bounds: list[float]
    index: str
    scene_before: str
    scene_after: str
    date_before: str
    date_after: str
    mean_change: float
    pct_loss: float
    pct_gain: float
    area_loss_km2: float
    area_gain_km2: float
    severity: str


class CarbonResponse(BaseModel):
    scene_before: str
    scene_after: str
    total_carbon_before_Mg: float
    total_carbon_after_Mg: float
    net_carbon_change_Mg: float
    co2_equivalent_change_Mg: float
    trend: str
