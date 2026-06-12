from fastapi import APIRouter
from ...database import init_schema
from ... import __version__

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    return {"status": "ok", "version": __version__}


@router.get("/")
async def root():
    return {
        "name": "EcoSentinel API",
        "version": __version__,
        "docs": "/docs",
        "web_app": "/app",
    }


@router.post("/init-db")
async def init_db():
    init_schema()
    return {"status": "database initialized"}
