"""Watchtower monitor management endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...monitoring import watchtower
from ..schemas import BBoxRequest

router = APIRouter(prefix="/monitors", tags=["watchtower"])


class MonitorCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    bbox: BBoxRequest
    geometry: Optional[dict] = None
    index: str = Field("ndvi", pattern="^(ndvi|ndwi|evi|savi|nbr|mndwi)$")
    threshold_pct: float = Field(15.0, ge=1, le=90,
                                 description="Alert when the index drops this % below baseline")
    webhook_url: Optional[str] = None
    alert_email: Optional[str] = None
    check_interval_hours: int = Field(6, ge=1, le=168)


@router.post("")
async def create(req: MonitorCreate):
    import asyncio
    try:
        return await asyncio.to_thread(
            watchtower.create_monitor,
            name=req.name,
            bbox=req.bbox.to_list(),
            geometry=req.geometry,
            index=req.index,
            threshold_pct=req.threshold_pct,
            webhook_url=req.webhook_url,
            alert_email=req.alert_email,
            check_interval_hours=req.check_interval_hours,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Monitor creation failed: {e}")


@router.get("")
async def list_all():
    return watchtower.list_monitors()


@router.delete("/{monitor_id}")
async def delete(monitor_id: str):
    watchtower.delete_monitor(monitor_id)
    return {"status": "deleted"}


@router.post("/{monitor_id}/check")
async def check_now(monitor_id: str):
    import asyncio
    try:
        return await asyncio.to_thread(watchtower.check_monitor, monitor_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Check failed: {e}")


@router.post("/check-all")
async def check_all():
    import asyncio
    return await asyncio.to_thread(watchtower.check_due_monitors)


@router.get("/{monitor_id}/history")
async def history(monitor_id: str):
    return watchtower.monitor_history(monitor_id)


@router.get("/alerts/feed")
async def alerts_feed():
    return watchtower.list_alerts()
