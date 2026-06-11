"""
OpsCanvas — FastAPI Application
==================================
Production FastAPI app. Same patterns as Sourciq (Agent 2).

Endpoints (Day 2):
    POST /incidents          — Submit alert, start graph run
    GET  /incidents/:run_id  — Get current run state
    POST /incidents/:run_id/review — Submit human decision

Auth:
    Google id_token verified server-side on every request.
    5 lifetime runs per account (same pattern as Sourciq).

Rate limiting:
    10 requests/minute per IP via slowapi.
"""

import logging
import os

import app.core.env  # noqa: F401  # load .env before app.api imports
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.api.incidents import router as incidents_router

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# ── Rate limiter ──────────────────────────────────────────────────
limiter = Limiter(key_func=get_remote_address)

# ── App ───────────────────────────────────────────────────────────
app = FastAPI(
    title="OpsCanvas API",
    description="Multi-agent incident response orchestration",
    version="1.0.0",
    docs_url="/docs",
    redoc_url=None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ── Middleware ────────────────────────────────────────────────────
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    allow_credentials=False,
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["*"],  # API Gateway handles host validation
)

# ── Routes ────────────────────────────────────────────────────────
app.include_router(incidents_router, prefix="/api")


# ── Health check ──────────────────────────────────────────────────
@app.get("/health", tags=["health"])
def health() -> dict:
    return {"status": "healthy", "version": "1.0.0", "agent": "opscanvas"}


# ── Global exception handler ──────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    logger.error("Unhandled exception: %s", exc, exc_info=True)
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )
