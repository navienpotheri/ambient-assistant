"""Duffel flight search - real GDS-backed offers, sandbox key is free and self-serve.

Search only. Booking would make us the merchant of record (Duffel expects the integrator
to collect payment before creating an order) - a real payment decision, not something to
back into by building the booking call first. See https://duffel.com/docs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger(__name__)

_BASE_URL = "https://api.duffel.com"
_API_VERSION = "v2"


class DuffelNotConfigured(Exception):
    pass


class DuffelRequestFailed(Exception):
    pass


@dataclass
class FlightOffer:
    airline: str
    price: str
    currency: str
    departure: str
    arrival: str
    duration: str
    stops: int


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.duffel_api_key}",
        "Duffel-Version": _API_VERSION,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _slice_summary(sl: dict) -> tuple[str, str, str, int]:
    segments = sl.get("segments", [])
    first, last = segments[0], segments[-1]
    return (
        first["departing_at"],
        last["arriving_at"],
        sl.get("duration", ""),
        max(0, len(segments) - 1),
    )


def search_flights(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str | None = None,
    cabin_class: str = "economy",
    max_results: int = 5,
) -> list[FlightOffer]:
    """One-way or round-trip search. Dates are ISO 'YYYY-MM-DD'. Raises on API errors."""
    if not settings.duffel_api_key:
        raise DuffelNotConfigured(
            "Flight search isn't set up yet - sign up at duffel.com and set DUFFEL_API_KEY "
            "to a test access token from your dashboard."
        )

    slices = [{"origin": origin, "destination": destination, "departure_date": departure_date}]
    if return_date:
        slices.append(
            {"origin": destination, "destination": origin, "departure_date": return_date}
        )

    payload = {
        "data": {
            "slices": slices,
            "passengers": [{"type": "adult"}],
            "cabin_class": cabin_class,
        }
    }
    resp = httpx.post(
        f"{_BASE_URL}/air/offer_requests",
        params={"return_offers": "true"},
        json=payload,
        headers=_headers(),
        timeout=30.0,
    )
    if resp.status_code >= 400:
        log.error("Duffel offer_requests failed (%s): %s", resp.status_code, resp.text[:500])
        raise DuffelRequestFailed(f"Duffel returned {resp.status_code}")

    offers = resp.json().get("data", {}).get("offers", [])
    offers.sort(key=lambda o: float(o.get("total_amount") or "inf"))
    offers = offers[:max_results]
    out: list[FlightOffer] = []
    for o in offers:
        sl = o.get("slices", [{}])[0]
        departing_at, arriving_at, duration, stops = _slice_summary(sl)
        out.append(
            FlightOffer(
                airline=(o.get("owner") or {}).get("name", "Unknown"),
                price=o.get("total_amount", "?"),
                currency=o.get("total_currency", ""),
                departure=departing_at,
                arrival=arriving_at,
                duration=duration,
                stops=stops,
            )
        )
    return out
