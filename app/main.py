from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from app.api import router
from app.config import settings

app = FastAPI(title=settings.app_name, version="0.1.0")

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "ghuptachara"}

@app.get("/")
def root() -> dict[str, str]:
    return {"name": settings.app_name, "status": "foundation", "docs": "/docs"}

app.include_router(router)

@app.get("/dashboard", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"))
