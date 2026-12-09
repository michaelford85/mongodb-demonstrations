"""FastAPI app: ACME Ag Marketing Platform (fictional demo)."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from . import db as dbmod
from .routers import performance, isolation, sync_router, one_db

app = FastAPI(title="ACME Ag Marketing Platform (demo)", version="0.1.0")

WEB_DIR = Path(__file__).resolve().parent.parent.parent / "web"

app.include_router(performance.router)
app.include_router(isolation.router)
app.include_router(sync_router.router)
app.include_router(one_db.router)


@app.on_event("startup")
async def startup():
    dbmod.connect()
    try:
        await dbmod.ensure_indexes()
    except Exception as exc:  # the time series collection may already exist
        if "already exists" not in str(exc) and "IndexOptionsConflict" not in str(exc):
            raise


@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/healthz")
async def healthz():
    await dbmod.db().command("ping")
    return {"ok": True}
