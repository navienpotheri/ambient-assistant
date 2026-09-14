from __future__ import annotations

import pytest

from app.integrations import ignav


@pytest.fixture(autouse=True)
def _api_key(monkeypatch):
    monkeypatch.setattr(ignav.settings, "ignav_api_key", "test-key")


def _itinerary(carrier, amount, segments=None):
    return {
        "price": {"amount": amount, "currency": "INR", "status": "verified"},
        "outbound": {
            "carrier": carrier,
            "duration_minutes": 130,
            "segments": segments or [
                {
                    "departure_time_local": "2026-12-01T06:00:00",
                    "arrival_time_local": "2026-12-01T08:10:00",
                }
            ],
        },
        "cabin_class": "economy",
        "requires_self_transfer": False,
        "ignav_id": f"id-{carrier}",
    }


def test_raises_when_not_configured(monkeypatch):
    monkeypatch.setattr(ignav.settings, "ignav_api_key", "")
    with pytest.raises(ignav.IgnavNotConfigured):
        ignav.search_flights("DEL", "BLR", "2026-12-01")


def test_search_parses_itineraries_and_hits_one_way(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"itineraries": [_itinerary("IndiGo", 4500)]}

    def fake_post(url, json, headers, timeout):
        captured.update(url=url, json=json, headers=headers)
        return FakeResp()

    monkeypatch.setattr(ignav.httpx, "post", fake_post)

    offers = ignav.search_flights("DEL", "BLR", "2026-12-01")

    assert captured["url"].endswith("/fares/one-way")
    assert captured["headers"]["X-Api-Key"] == "test-key"
    assert "return_date" not in captured["json"]
    assert len(offers) == 1
    assert offers[0].airline == "IndiGo"
    assert offers[0].price == "4500"
    assert offers[0].currency == "INR"
    assert offers[0].stops == 0
    assert offers[0].ignav_id == "id-IndiGo"


def test_search_with_return_date_hits_round_trip(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"itineraries": []}

    def fake_post(url, json, headers, timeout):
        captured.update(url=url, json=json)
        return FakeResp()

    monkeypatch.setattr(ignav.httpx, "post", fake_post)
    ignav.search_flights("DEL", "BLR", "2026-12-01", return_date="2026-12-10")

    assert captured["url"].endswith("/fares/round-trip")
    assert captured["json"]["return_date"] == "2026-12-10"


def test_search_sorts_cheapest_first(monkeypatch):
    class FakeResp:
        status_code = 200

        def json(self):
            return {"itineraries": [
                _itinerary("Pricey Air", 9000),
                _itinerary("Budget Air", 3000),
                _itinerary("Mid Air", 5000),
            ]}

    monkeypatch.setattr(ignav.httpx, "post", lambda *a, **kw: FakeResp())
    offers = ignav.search_flights("DEL", "BLR", "2026-12-01")

    assert [o.airline for o in offers] == ["Budget Air", "Mid Air", "Pricey Air"]


def test_search_raises_on_api_error(monkeypatch):
    class FakeResp:
        status_code = 401
        text = "unauthorized"

    monkeypatch.setattr(ignav.httpx, "post", lambda *a, **kw: FakeResp())
    with pytest.raises(ignav.IgnavRequestFailed):
        ignav.search_flights("DEL", "BLR", "2026-12-01")


def test_booking_links_flattens_options(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "booking_options": [
                    {"legs": ["outbound"], "links": [
                        {"provider_name": "IndiGo", "provider_type": "airline",
                         "fare_name": None, "price": None, "url": "https://indigo.example/book"},
                    ]},
                    {"legs": ["outbound"], "links": [
                        {"provider_name": "OTA", "provider_type": "third_party",
                         "fare_name": None, "price": None, "url": "https://ota.example/book"},
                    ]},
                ]
            }

    def fake_post(url, json, headers, timeout):
        captured.update(url=url, json=json)
        return FakeResp()

    monkeypatch.setattr(ignav.httpx, "post", fake_post)
    links = ignav.booking_links("id-IndiGo")

    assert captured["url"].endswith("/fares/booking-links")
    assert captured["json"] == {"ignav_id": "id-IndiGo"}
    assert [l["provider_name"] for l in links] == ["IndiGo", "OTA"]


def test_booking_links_raises_when_not_configured(monkeypatch):
    monkeypatch.setattr(ignav.settings, "ignav_api_key", "")
    with pytest.raises(ignav.IgnavNotConfigured):
        ignav.booking_links("id-1")
