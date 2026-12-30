import base64
import hashlib
from pathlib import Path
from secrets import compare_digest
from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from app.api import get_session, router
from app.models import Article, ArticleMention, ArticleTopic, CollectionRun, HostThrottle, ResearchCase, ResearchEvidence, ResearchSnapshot, Source
from app.research import router as research_router
from app.source_admin import router as source_admin_router
from app.monitor_api import router as monitor_router
from app.models import AnalysisState, Story, StoryArticle, StoryToken, Watchlist, Alert, AlertEvidence
from app.config import settings
from app.origin import write_origin_allowed

app = FastAPI(title=settings.app_name, version="0.5.0")

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "ghuptachara"}

@app.get("/ready")
def readiness(session=Depends(get_session)):
    try:
        for model in (Source, Article, ArticleTopic, ArticleMention, CollectionRun, HostThrottle, ResearchCase, ResearchEvidence, ResearchSnapshot,
                      AnalysisState, Story, StoryArticle, StoryToken, Watchlist, Alert, AlertEvidence):
            session.execute(select(model).limit(0))
    except SQLAlchemyError:
        return JSONResponse({"status": "not_ready", "detail": "Database unavailable or schema outdated; run migrations."}, status_code=503)
    return {"status": "ready"}


@app.get("/")
def root() -> dict[str, str]:
    return {"name": settings.app_name, "status": "analyst-pilot", "dashboard": "/dashboard", "docs": "/docs"}

app.include_router(router)
app.include_router(research_router)
app.include_router(source_admin_router)
app.include_router(monitor_router)

@app.get("/dashboard", include_in_schema=False)
def dashboard():
    return analyst_page("dashboard.html")

@app.get("/research", include_in_schema=False)
def research_desk():
    return analyst_page("research.html")

@app.get("/monitor", include_in_schema=False)
def monitoring_desk():
    return analyst_page("monitor.html")

def analyst_page(filename):
    path = Path(__file__).with_name(filename)
    script = path.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    policy = (f"default-src 'self'; script-src 'sha256-{digest}'; style-src 'self' 'unsafe-inline'; "
              "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
    return FileResponse(path, headers={"Content-Security-Policy": policy})

if (settings.production or settings.public_origin) and len(settings.access_token) < 32:
    raise RuntimeError("Production or configured public origin requires GC_ACCESS_TOKEN of at least 32 characters")

@app.middleware("http")
async def security(request: Request, call_next):
    # Unauthenticated dev use is deliberately loopback-only. Prevent browser DNS rebinding.
    if not settings.access_token and request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        return JSONResponse({"detail": "Unauthenticated mode is restricted to local hosts"}, status_code=403)
    if settings.access_token and request.url.path != "/health":
        authorization = request.headers.get("authorization", "")
        valid = False
        if authorization.startswith("Basic "):
            try:
                decoded = base64.b64decode(authorization[6:], validate=True).decode()
                username, _, password = decoded.partition(":")
                valid = username == "analyst" and compare_digest(password.encode(), settings.access_token.encode())
            except (ValueError, UnicodeError):
                pass
        if not valid:
            return JSONResponse({"detail": "Authentication required"}, status_code=401, headers={"WWW-Authenticate": 'Basic realm="GhuptaChara"'})
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        # The operator-configured browser-facing origin overrides the internal
        # transport scheme/host. Do not infer trust from client-supplied
        # Forwarded or X-Forwarded-* headers. When unset, use the ASGI origin.
        expected_origin = settings.public_origin or f"{request.url.scheme}://{request.url.netloc}"
        if (request.headers.getlist("X-GC-Write") != ["1"]
                or "cross-site" in request.headers.getlist("Sec-Fetch-Site")
                or not write_origin_allowed(request.headers.getlist("origin"), expected_origin)):
            return JSONResponse({"detail": "Same-origin write request required"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response
