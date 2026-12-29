import base64
import hashlib
from pathlib import Path
from secrets import compare_digest
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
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
    path = Path(__file__).with_name("dashboard.html")
    script = path.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    policy = (f"default-src 'self'; script-src 'sha256-{digest}'; style-src 'self' 'unsafe-inline'; "
              "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
    return FileResponse(path, headers={"Content-Security-Policy": policy})

if settings.production and len(settings.access_token) < 32:
    raise RuntimeError("Production requires GC_ACCESS_TOKEN of at least 32 characters")

@app.middleware("http")
async def security(request: Request, call_next):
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
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response
