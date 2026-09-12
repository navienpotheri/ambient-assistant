from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from app.integrations import ola


@pytest.fixture(autouse=True)
def _utm_source(monkeypatch):
    monkeypatch.setattr(ola.settings, "ola_utm_source", "test-affiliate-token")


def test_raises_when_not_configured(monkeypatch):
    monkeypatch.setattr(ola.settings, "ola_utm_source", "")
    with pytest.raises(ola.OlaNotConfigured):
        ola.build_ride_deeplink("Airport")


def test_uses_pickup_coords_when_given(monkeypatch):
    monkeypatch.setattr(ola, "geocode", lambda addr: (12.9, 77.6))
    link = ola.build_ride_deeplink("Airport", pickup="Home", pickup_coords=(13.0, 77.5))

    qs = parse_qs(urlparse(link).query)
    assert qs["utm_source"] == ["test-affiliate-token"]
    assert qs["lat"] == ["13.0"]
    assert qs["lng"] == ["77.5"]
    assert qs["address"] == ["Home"]
    assert qs["drop_address"] == ["Airport"]
    assert qs["drop_lat"] == ["12.9"]
    assert qs["drop_lng"] == ["77.6"]


def test_omits_pickup_coords_when_ungeocodable_and_no_coords(monkeypatch):
    monkeypatch.setattr(ola, "geocode", lambda addr: None)
    link = ola.build_ride_deeplink("Airport")
    qs = parse_qs(urlparse(link).query)
    assert "lat" not in qs
    assert "lng" not in qs
    assert "address" not in qs
    assert qs["drop_address"] == ["Airport"]
    assert "drop_lat" not in qs
