from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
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

_cors_origins = [
    "http://localhost:5720",
    "http://127.0.0.1:5720",
    "http://localhost:8720",
    "http://127.0.0.1:8720",
]
if settings.public_base_url.strip():
    _cors_origins.append(settings.public_base_url.strip().rstrip("/"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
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

def _resolve_spa_asset(dist_root: Path, full_path: str) -> Path | None:
    """Strictly confine SPA static asset resolution inside FRONTEND_DIST (blocks path traversal & symlink escape)."""
    if not full_path:
        return None
    dist_root = dist_root.resolve()
    if "\x00" in full_path or "\\" in full_path or full_path.startswith("/"):
        raise HTTPException(status_code=404, detail="Not Found")
    parts = Path(full_path).parts
    if any(p in ("..", "") for p in parts):
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        candidate = (dist_root / full_path).resolve()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Not Found") from exc
    if not candidate.is_relative_to(dist_root):
        raise HTTPException(status_code=404, detail="Not Found")
    if candidate.is_file():
        return candidate
    return None


if FRONTEND_DIST.exists():
    _dist_root = FRONTEND_DIST.resolve()
    assets_dir = _dist_root / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        asset = _resolve_spa_asset(_dist_root, full_path)
        if asset is not None:
            return FileResponse(asset)
        return FileResponse(_dist_root / "index.html")
