"""FastAPI application entry point."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

import os

from ..database import init_schema
from .. import __version__
from .routes.health import router as health_router
from .routes.analysis import router as analysis_router
from .routes.monitors import router as monitors_router

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"

app = FastAPI(
    title="EcoSentinel",
    description="AI-powered satellite environmental monitoring API",
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
)

# Origins are allowlisted via ECOSENTINEL_CORS_ORIGINS (comma-separated).
# Defaults to local dev only; wildcard "*" is never used with credentials.
_cors_origins = [
    o.strip()
    for o in os.environ.get(
        "ECOSENTINEL_CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000"
    ).split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(analysis_router)
app.include_router(monitors_router)
app.mount("/app", StaticFiles(directory=STATIC_DIR, html=True), name="app")

WATCHTOWER_TICK_SECONDS = 1800  # look for due monitors every 30 min


@app.on_event("startup")
async def startup():
    import asyncio

    init_schema()

    async def watchtower_loop():
        from ..monitoring.watchtower import check_due_monitors
        await asyncio.sleep(30)  # let the server settle first
        while True:
            try:
                await asyncio.to_thread(check_due_monitors)
            except Exception:
                pass  # scheduler must survive any single failure
            await asyncio.sleep(WATCHTOWER_TICK_SECONDS)

    asyncio.create_task(watchtower_loop())
