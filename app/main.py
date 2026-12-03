"""GENESIS: ask one question about a genome, without seeing the genome."""

import logging
from pathlib import Path

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import admin, auth, consents, projects, questions
from app.core.config import ALLOWED_HOSTS, PURPOSES
from app.db.database import get_connection
from app.services.question_service import Refused

STATIC = Path(__file__).parent / "static"
log = logging.getLogger("genesis")

app = FastAPI(title="GENESIS", version="1.0.0",
              description="Ask one question about a genome, without seeing the genome.")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

# /docs loads its own scripts from elsewhere, so it needs looser rules than the app.
PAGE_RULES = ("default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
              "form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def safe_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path not in ("/docs", "/redoc"):
        response.headers["Content-Security-Policy"] = PAGE_RULES
    # Pages may be kept if rechecked each time. Answers must never be kept at all.
    is_page = request.url.path == "/" or request.url.path.startswith("/static")
    response.headers["Cache-Control"] = "no-cache" if is_page else "no-store"
    return response


@app.exception_handler(Refused)
def refused(request: Request, exc: Refused):
    return JSONResponse({"detail": exc.message, "stopped_at": exc.stopped_at}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
def not_filled_in_right(request: Request, exc: RequestValidationError):
    """One plain sentence. The default reply repeats what was typed, passwords included."""
    problem = exc.errors()[0]
    field = str(problem["loc"][-1]).replace("_", " ")
    message = problem["msg"].removeprefix("Value error, ") if problem["type"] == "value_error" else f"Please check “{field}”: {problem['msg'].lower()}."
    return JSONResponse({"detail": message}, status_code=422)


@app.exception_handler(psycopg.Error)
def database_trouble(request: Request, exc: psycopg.Error):
    log.error("Database error on %s: %s", request.url.path, exc)
    return JSONResponse({"detail": "The database isn't available right now. Please try again in a moment."}, status_code=503)


@app.get("/health", tags=["status"])
def health():
    with get_connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "healthy"}


@app.get("/purposes", tags=["status"])
def purposes():
    return PURPOSES


for part in (auth, consents, projects, questions, admin):
    app.include_router(part.router)


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
