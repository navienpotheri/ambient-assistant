from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401  - register mappers before create_all
from app.db import Base, engine
from app.routes import (
    api,
    health,
    ingest,
    meta_whatsapp,
    mock,
    oauth,
    share,
    slack,
    sms,
    voice,
    web,
    whatsapp,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Phase 0: create tables on boot. Phase 1 moves to Alembic migrations.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Ambient Assistant - Phase 0", lifespan=lifespan)
app.include_router(health.router)
app.include_router(oauth.router)
app.include_router(sms.router)
app.include_router(whatsapp.router)
app.include_router(meta_whatsapp.router)
app.include_router(slack.router)
app.include_router(voice.router)
app.include_router(share.router)
app.include_router(mock.router)
app.include_router(ingest.router)
app.include_router(api.router)
app.include_router(web.router)
