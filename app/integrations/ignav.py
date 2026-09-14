"""Ignav flight search - self-serve signup (just email+password, no business/country
gate like Duffel's), real fares plus direct airline/OTA booking-page links.

Search + link-out only, same pattern as the Uber/Ola deep links - we never touch payment
or become the merchant of record. See https://ignav.com/docs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger(__name__)

_BASE_URL = "https://ignav.com/api"


class IgnavNotConfigured(Exception):
    pass


class IgnavRequestFailed(Exception):
    pass


@dataclass
class FlightOffer:
    airline: str
    price: str
    currency: str
    departure: str
    arrival: str
    duration_minutes: int
    stops: int
    ignav_id: str


def _headers() -> dict[str, str]:
    return {"X-Api-Key": settings.ignav_api_key, "Content-Type": "application/json"}


def _require_configured() -> None:
    if not settings.ignav_api_key:
        raise IgnavNotConfigured(
            "Flight search isn't set up yet - sign up at ignav.com and set "
            "IGNAV_API_KEY to the key from your dashboard."
        )


def _leg_summary(leg: dict) -> tuple[str, str, int]:
    segments = leg.get("segments", [])
    first, last = segments[0], segments[-1]
    return (
        first.get("departure_time_local", ""),
        last.get("arrival_time_local", ""),
        max(0, len(segments) - 1),
    )


def search_flights(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str | None = None,
    cabin_class: str = "economy",
    max_results: int = 5,
    market: str = "IN",
) -> list[FlightOffer]:
    """One-way or round-trip search. Dates are ISO 'YYYY-MM-DD'. `market` is a 2-letter
    country code controlling result currency/locale - Ignav defaults to "US" if omitted,
    which is the wrong currency for this app's assumed India-based user. Raises on API errors.
    """
    _require_configured()

    path = "round-trip" if return_date else "one-way"
    payload: dict = {
        "origin": origin,
        "destination": destination,
        "departure_date": departure_date,
        "cabin_class": cabin_class,
        "market": market,
    }
    if return_date:
        payload["return_date"] = return_date

    resp = httpx.post(f"{_BASE_URL}/fares/{path}", json=payload, headers=_headers(), timeout=30.0)
    if resp.status_code >= 400:
        log.error("Ignav %s search failed (%s): %s", path, resp.status_code, resp.text[:500])
        raise IgnavRequestFailed(f"Ignav returned {resp.status_code}")

    itineraries = resp.json().get("itineraries", [])
    itineraries.sort(key=lambda it: (it.get("price") or {}).get("amount", float("inf")))
    itineraries = itineraries[:max_results]

    out: list[FlightOffer] = []
    for it in itineraries:
        outbound = it.get("outbound", {})
        departing_at, arriving_at, stops = _leg_summary(outbound)
        price = it.get("price", {})
        out.append(
            FlightOffer(
                airline=outbound.get("carrier", "Unknown"),
                price=str(price.get("amount", "?")),
                currency=price.get("currency", ""),
                departure=departing_at,
                arrival=arriving_at,
                duration_minutes=outbound.get("duration_minutes", 0),
                stops=stops,
                ignav_id=it.get("ignav_id", ""),
            )
        )
    return out


def booking_links(ignav_id: str) -> list[dict]:
    """Real airline/OTA URLs for one itinerary returned by search_flights(). Can be empty."""
    _require_configured()

    resp = httpx.post(
        f"{_BASE_URL}/fares/booking-links",
        json={"ignav_id": ignav_id},
        headers=_headers(),
        timeout=30.0,
    )
    if resp.status_code >= 400:
        log.error("Ignav booking-links failed (%s): %s", resp.status_code, resp.text[:500])
        raise IgnavRequestFailed(f"Ignav returned {resp.status_code}")

    links: list[dict] = []
    for option in resp.json().get("booking_options", []):
        links.extend(option.get("links", []))
    return links
