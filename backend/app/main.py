import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database.connection import engine, SessionLocal
from app.database.base import Base
from app.database.seed import seed_database_if_empty
import app.models  # Ensure all SQLAlchemy models are registered
from app.utils.log_redaction import install_sensitive_log_filters
from app.routes import (
    health_router,
    accidents_router,
    ambulances_router,
    emergencies_router,
    hospitals_router,
    notifications_router,
    routing_router,
    ws_router,
    auth_router,
    traffic_router,
    audits_router,
    incidents_router,
    ml_advisory_router,
    fleet_v1_router,
    hospitals_v1_router,
    assignments_v1_router,
    routing_v1_router,
    dispatch_v1_router,
    handover_v1_router,
    analytics_v1_router,
    reports_v1_router,
    notifications_v1_router,
    resource_requests_v1_router,
    hospital_staff_v1_router,
)

# Configure logging
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
install_sensitive_log_filters()
logger = logging.getLogger("sern.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    install_sensitive_log_filters()
    is_prod = settings.APP_ENV.strip().lower() == "production"
    if not is_prod:
        # Local/dev convenience: ensure tables exist; production uses Alembic migrations.
        logger.info("Initializing database tables for SERN MVP...")
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables initialized successfully.")

    # Seed initial data if tables are empty (race-safe)
    try:
        with SessionLocal() as db_session:
            seed_database_if_empty(db_session)
    except Exception as exc:
        logger.warning("Could not run initial seed: %s", exc)

    yield
    # Application shutdown
    logger.info("Shutting down SERN application...")


_disable_docs = settings.APP_ENV.strip().lower() == "production" and not settings.DEBUG
app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "SERN (Smart Emergency Response Network) Backend MVP API. "
        "Coordinates vehicle accident detection, explicit confirmation, nearest-ambulance dispatch, "
        "emergency lifecycle management, hospital alerts, and Member 4 routing boundary integration."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if _disable_docs else "/docs",
    redoc_url=None if _disable_docs else "/redoc",
    openapi_url=None if _disable_docs else "/openapi.json",
)

# CORS Middleware
# Standard CORS security: allow_credentials=True cannot be combined with wildcard origins ["*"].
origins = settings.CORS_ORIGINS if isinstance(settings.CORS_ORIGINS, list) else [settings.CORS_ORIGINS]
is_wildcard = any(str(o).strip() == "*" for o in origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False if is_wildcard else True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Exception handler for unhandled errors
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error("Unhandled exception at %s %s: %s", request.method, request.url, exc, exc_info=True)
    content = {"detail": "Internal server error occurred."}
    if settings.DEBUG:
        content["error"] = str(exc)
    return JSONResponse(
        status_code=500,
        content=content
    )


# Register API Routers under /api
app.include_router(health_router, prefix="/api")
app.include_router(accidents_router, prefix="/api")
app.include_router(ambulances_router, prefix="/api")
app.include_router(emergencies_router, prefix="/api")
app.include_router(hospitals_router, prefix="/api")
app.include_router(notifications_router, prefix="/api")
app.include_router(routing_router, prefix="/api")
app.include_router(traffic_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(ws_router, prefix="/api")

# Phase 2 API Routers under /api/v1
app.include_router(audits_router, prefix="/api/v1")
app.include_router(incidents_router, prefix="/api/v1")
app.include_router(ml_advisory_router, prefix="/api/v1")
app.include_router(fleet_v1_router, prefix="/api/v1")
app.include_router(hospitals_v1_router, prefix="/api/v1")
app.include_router(assignments_v1_router, prefix="/api/v1")
app.include_router(routing_v1_router, prefix="/api/v1")
app.include_router(dispatch_v1_router, prefix="/api/v1")
app.include_router(handover_v1_router, prefix="/api/v1")
app.include_router(analytics_v1_router, prefix="/api/v1")
app.include_router(reports_v1_router, prefix="/api/v1")
app.include_router(notifications_v1_router, prefix="/api/v1")
app.include_router(resource_requests_v1_router, prefix="/api/v1")
app.include_router(hospital_staff_v1_router, prefix="/api/v1")


@app.get("/")
def root():
    return {
        "service": settings.APP_NAME,
        "docs_url": "/docs",
        "health_url": "/api/health"
    }

