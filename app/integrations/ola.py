"""Ola Ride Request deep links - same zero-credential pattern as Uber's.

Unlike Uber's self-serve client_id, Ola's utm_source affiliate token is invite-only: email
affiliates@olacabs.com to request one. Once granted, the mechanism is identical in spirit:
the link opens the user's own logged-in Ola app with pickup/dropoff pre-filled, and they
confirm and pay themselves - we never see a login or payment method.
https://developers.olacabs.com/docs/deep-linking
"""

from __future__ import annotations

from urllib.parse import urlencode

from app.config import settings
from app.ingest.location import geocode


class OlaNotConfigured(Exception):
    pass


def build_ride_deeplink(
    destination: str,
    pickup: str | None = None,
    pickup_coords: tuple[float, float] | None = None,
) -> str:
    """Build a universal link that opens Ola with pickup/dropoff pre-filled.

    `pickup_coords` (the user's last shared phone location) is preferred over geocoding
    `pickup` text. With neither, pickup is left unset and Ola defaults to current location.
    """
    if not settings.ola_utm_source:
        raise OlaNotConfigured(
            "Ola isn't set up yet - Ola's deep-link affiliate token is invite-only; email "
            "affiliates@olacabs.com to request one, then set OLA_UTM_SOURCE."
        )

    params: dict[str, str] = {"utm_source": settings.ola_utm_source, "landing_page": "bk"}

    coords = pickup_coords or (geocode(pickup) if pickup else None)
    if coords:
        params["lat"], params["lng"] = str(coords[0]), str(coords[1])
    if pickup:
        params["address"] = pickup

    drop_coords = geocode(destination)
    if drop_coords:
        params["drop_lat"], params["drop_lng"] = str(drop_coords[0]), str(drop_coords[1])
    params["drop_address"] = destination

    return "https://olawebcdn.com/assets/ola-universal-link.html?" + urlencode(params)
