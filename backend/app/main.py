from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.router import router as api_router
from .config import ROOT_DIR, settings
from .database import init_db
from .services.feishu_bridge import feishu_bridge

FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    feishu_bridge.start_background()
    yield


app = FastAPI(
    title="Beacon",
    description="Multi-project autonomous growth & launch control plane",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def optional_api_token_guard(request: Request, call_next):
    token = settings.beacon_api_token.strip()
    if token and request.url.path.startswith("/api/v1") and request.url.path != "/api/v1/health":
        auth = request.headers.get("Authorization", "")
        header_token = request.headers.get("X-Beacon-Token", "")
        if auth != f"Bearer {token}" and header_token != token:
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)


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
