"""Location ingestion: record a phone fix and reverse-geocode it (OSM Nominatim)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import LocationPing

log = logging.getLogger(__name__)


def reverse_geocode(lat: float, lon: float) -> tuple[str | None, str | None]:
    """Return (place_label, area). Best-effort; returns (None, None) on any failure."""
    try:
        resp = httpx.get(
            f"{settings.nominatim_url}/reverse",
            params={"format": "jsonv2", "lat": lat, "lon": lon, "zoom": 16},
            headers={"User-Agent": settings.nominatim_user_agent},
            timeout=6.0,
        )
        resp.raise_for_status()
        data = resp.json()
        addr = data.get("address", {})
        place = data.get("name") or addr.get("road") or data.get("display_name", "").split(",")[0]
        area = (
            addr.get("neighbourhood")
            or addr.get("suburb")
            or addr.get("city")
            or addr.get("town")
            or addr.get("village")
            or addr.get("state")
        )
        return (place or None), (area or None)
    except Exception as exc:  # noqa: BLE001 - geocoding is optional
        log.warning("reverse geocode failed: %s", exc)
        return None, None


def geocode(address: str) -> tuple[float, float] | None:
    """Forward-geocode a free-text address to (lat, lon). Best-effort; None on any failure."""
    try:
        resp = httpx.get(
            f"{settings.nominatim_url}/search",
            params={"format": "jsonv2", "q": address, "limit": 1},
            headers={"User-Agent": settings.nominatim_user_agent},
            timeout=6.0,
        )
        resp.raise_for_status()
        results = resp.json()
        if not results:
            return None
        return float(results[0]["lat"]), float(results[0]["lon"])
    except Exception as exc:  # noqa: BLE001 - geocoding is optional
        log.warning("forward geocode failed for %r: %s", address, exc)
        return None


def record_ping(
    db: Session,
    user_id: int,
    *,
    lat: float,
    lon: float,
    accuracy_m: float | None = None,
    source: str = "manual",
    occurred_at: datetime | None = None,
    geocode: bool = True,
) -> LocationPing:
    place, area = (None, None)
    if geocode:
        place, area = reverse_geocode(lat, lon)
    ping = LocationPing(
        user_id=user_id,
        lat=lat,
        lon=lon,
        accuracy_m=accuracy_m,
        source=source,
        place=place,
        area=area,
        occurred_at=occurred_at or datetime.now(timezone.utc),
    )
    db.add(ping)
    db.commit()
    return ping
