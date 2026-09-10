from __future__ import annotations

from fastapi import APIRouter

from app.config import settings

router = APIRouter()


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/")
def index() -> dict:
    return {
        "service": "ambient-assistant",
        "phase": 0,
        "connect_google": f"{settings.public_base_url}/oauth/google/start",
    }
