"""Uber Ride Request deep links - opens the user's own Uber app with a ride pre-filled.

This is deliberately NOT the Rides API endpoint that requests a ride automatically (that
needs Uber business approval, and would need us to hold the user's Uber credentials or a
delegated OAuth token). A deep link needs no credentials from us at all: it hands the
already-installed, already-logged-in Uber app a pickup/dropoff, and the user taps to confirm
and pay inside their own real app. Self-serve, no approval, no account access.
https://developer.uber.com/docs/riders/ride-requests/tutorials/deep-links/introduction
"""

from __future__ import annotations

import json
from urllib.parse import quote, urlencode

from app.config import settings
from app.ingest.location import geocode


class UberNotConfigured(Exception):
    pass


def _location_obj(address: str, coords: tuple[float, float] | None) -> dict:
    obj: dict = {"addressLine1": address}
    if coords is not None:
        obj["latitude"], obj["longitude"] = coords
    return obj


def build_ride_deeplink(
    destination: str,
    pickup: str | None = None,
    pickup_coords: tuple[float, float] | None = None,
) -> str:
    """Build a universal link that opens Uber with pickup/dropoff pre-filled.

    `pickup_coords` (the user's last shared phone location) is preferred over geocoding
    `pickup` text, since it's exact. With neither, pickup falls back to "current location"
    as resolved live by the Uber app itself.
    """
    if not settings.uber_client_id:
        raise UberNotConfigured(
            "Uber isn't set up yet - register a free app at developer.uber.com to get a "
            "client_id, then set UBER_CLIENT_ID."
        )

    params: dict[str, str] = {"client_id": settings.uber_client_id}

    if pickup_coords:
        params["pickup"] = json.dumps(_location_obj(pickup or "Pickup", pickup_coords))
    elif pickup:
        params["pickup"] = json.dumps(_location_obj(pickup, geocode(pickup)))
    else:
        params["pickup"] = "my_location"

    params["drop[0]"] = json.dumps(_location_obj(destination, geocode(destination)))

    return "https://m.uber.com/looking?" + urlencode(params, quote_via=quote)
