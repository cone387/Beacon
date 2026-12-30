from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .api.auth import auth_router
from .api.router import public_router, router as api_router
from .config import ROOT_DIR, settings
from .database import init_db
from .services.feishu_bridge import feishu_bridge
from .services.scheduler import beacon_scheduler

FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    feishu_bridge.start_background()
    beacon_scheduler.start_background()
    try:
        yield
    finally:
        beacon_scheduler.stop()


app = FastAPI(
    title="Beacon",
    description="Multi-project autonomous growth & launch control plane",
    version="0.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.effective_session_secret,
    session_cookie="beacon_session",
    same_site="lax",
    https_only=settings.public_base_url.startswith("https://"),
    max_age=7 * 24 * 3600,
)

app.include_router(public_router)
app.include_router(auth_router)
app.include_router(api_router)

if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
