from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import sentry_sdk
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401  - register mappers before create_all
from app.config import settings
from app.db import Base, engine
from app.routes import (
    api,
    health,
    ingest,
    legal,
    meta_whatsapp,
    mock,
    oauth,
    phone_link,
    share,
    slack,
    slack_oauth,
    sms,
    voice,
    web,
    whatsapp,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

if settings.sentry_dsn:
    # No code changes needed anywhere else - every existing log.exception() call and
    # every unhandled route/background-task exception is captured automatically.
    sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.app_env)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Phase 0: create tables on boot. Phase 1 moves to Alembic migrations.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Caff2 - Phase 0", lifespan=lifespan)
app.include_router(health.router)
app.include_router(oauth.router)
app.include_router(sms.router)
app.include_router(whatsapp.router)
app.include_router(meta_whatsapp.router)
app.include_router(slack.router)
app.include_router(slack_oauth.router)
app.include_router(voice.router)
app.include_router(share.router)
app.include_router(phone_link.router)
app.include_router(legal.router)
app.include_router(mock.router)
app.include_router(ingest.router)
app.include_router(api.router)
app.include_router(web.router)

# The built dashboard SPA (frontend/npm run build). Mounted conditionally - a fresh
# checkout/CI environment that hasn't run the frontend build yet shouldn't fail to boot
# over a missing directory; app/routes/web.py::app_home already 503s with a clear message
# if someone hits /app without this mount having anything to serve.
_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/static", StaticFiles(directory=_frontend_dist), name="spa-static")
else:
    logging.getLogger(__name__).warning(
        "frontend/dist not found - dashboard UI won't be served until `npm run build` "
        "is run in frontend/"
    )
