"""The API application. Run locally with:  uv run uvicorn app.main:app --reload"""

from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.auth.router import router as auth_router
from app.config import get_settings
from app.db.session import transaction
from app.routers.agreements import router as agreements_router
from app.routers.contracts import router as contracts_router
from app.routers.customers import router as customers_router
from app.routers.feedback import router as feedback_router
from app.routers.forms import router as forms_router
from app.routers.invoicing import router as invoicing_router
from app.routers.issues import router as issues_router
from app.routers.leases import router as leases_router
from app.routers.organization import router as organization_router
from app.routers.overview import router as overview_router
from app.routers.ownerships import router as ownerships_router
from app.routers.payments import router as payments_router
from app.routers.professionals import router as professionals_router
from app.routers.properties import router as properties_router
from app.routers.tenants import router as tenants_router
from app.routers.users import router as users_router

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def create_app() -> FastAPI:
    settings = get_settings()
    # The interactive API pages are for development; production serves only the API itself.
    docs = {"docs_url": "/api/docs", "openapi_url": "/api/openapi.json"} if settings.is_local else {"docs_url": None, "openapi_url": None}
    app = FastAPI(title="Property Management API", redoc_url=None, **docs)

    @app.middleware("http")
    async def security(request: Request, call_next) -> Response:
        # A browser says where a request comes from (Origin). A change coming from another site is
        # refused, on top of the cookie's SameSite=Strict.
        origin = request.headers.get("origin")
        if request.method not in SAFE_METHODS and origin and urlparse(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "cross_site_request"}, status_code=403)

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"  # cannot be embedded in another site
        response.headers["Cache-Control"] = "no-store"  # personal data is never kept in a browser or proxy cache
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    @app.exception_handler(IntegrityError)
    async def conflict(request: Request, exc: IntegrityError) -> JSONResponse:
        # A database rule refused the change. The details may contain personal data: they are not returned.
        return JSONResponse({"detail": "conflict"}, status_code=409)

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, str]:
        with transaction() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(customers_router)
    app.include_router(properties_router)
    app.include_router(ownerships_router)
    app.include_router(tenants_router)
    app.include_router(leases_router)
    app.include_router(issues_router)
    app.include_router(professionals_router)
    app.include_router(users_router)
    app.include_router(organization_router)
    app.include_router(forms_router)
    app.include_router(agreements_router)
    app.include_router(contracts_router)
    app.include_router(payments_router)
    app.include_router(overview_router)
    app.include_router(invoicing_router)
    app.include_router(feedback_router)
    if settings.admin_dist:
        _serve_admin(app, Path(settings.admin_dist))
    return app


def _serve_admin(app: FastAPI, dist: Path) -> None:
    """Serves the built manager app next to the API: its files, and index.html for the app's own addresses
    (/customers/…), which the app routes in the browser. Registered last, so the API's routes come first."""
    dist = dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError(f"ADMIN_DIST has no index.html: build the app first (npm run build in apps/admin): {dist}")
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def admin_app(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "not_found")
        file = (dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(dist):
            return FileResponse(file)
        return FileResponse(index)


app = create_app()
