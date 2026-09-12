from __future__ import annotations

import json

import pytest

from app.integrations import uber


@pytest.fixture(autouse=True)
def _client_id(monkeypatch):
    monkeypatch.setattr(uber.settings, "uber_client_id", "test-client-id")


def test_raises_when_not_configured(monkeypatch):
    monkeypatch.setattr(uber.settings, "uber_client_id", "")
    with pytest.raises(uber.UberNotConfigured):
        uber.build_ride_deeplink("SFO Airport")


def test_uses_pickup_coords_when_given(monkeypatch):
    monkeypatch.setattr(uber, "geocode", lambda addr: (37.62, -122.38))
    link = uber.build_ride_deeplink("SFO Airport", pickup="Home", pickup_coords=(37.77, -122.41))

    assert link.startswith("https://m.uber.com/looking?")
    assert "client_id=test-client-id" in link
    pickup_json = json.loads(_query_value(link, "pickup"))
    assert pickup_json["latitude"] == 37.77
    assert pickup_json["longitude"] == -122.41
    assert pickup_json["addressLine1"] == "Home"


def test_falls_back_to_my_location_with_no_pickup_info(monkeypatch):
    monkeypatch.setattr(uber, "geocode", lambda addr: None)
    link = uber.build_ride_deeplink("SFO Airport")
    assert _query_value(link, "pickup") == "my_location"


def test_geocodes_pickup_text_when_no_coords(monkeypatch):
    calls = []

    def fake_geocode(addr):
        calls.append(addr)
        return (12.0, 34.0)

    monkeypatch.setattr(uber, "geocode", fake_geocode)
    link = uber.build_ride_deeplink("SFO Airport", pickup="210 Bryant St")

    assert calls == ["210 Bryant St", "SFO Airport"]
    pickup_json = json.loads(_query_value(link, "pickup"))
    assert pickup_json == {"addressLine1": "210 Bryant St", "latitude": 12.0, "longitude": 34.0}


def test_drop_falls_back_to_address_only_when_ungeocodable(monkeypatch):
    monkeypatch.setattr(uber, "geocode", lambda addr: None)
    link = uber.build_ride_deeplink("somewhere vague")
    drop_json = json.loads(_query_value(link, "drop[0]"))
    assert drop_json == {"addressLine1": "somewhere vague"}


def _query_value(url: str, key: str) -> str:
    from urllib.parse import parse_qs, urlparse

    qs = parse_qs(urlparse(url).query)
    return qs[key][0]
