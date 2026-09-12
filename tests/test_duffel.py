from __future__ import annotations

import pytest

from app.integrations import duffel


@pytest.fixture(autouse=True)
def _api_key(monkeypatch):
    monkeypatch.setattr(duffel.settings, "duffel_api_key", "test-key")


def test_raises_when_not_configured(monkeypatch):
    monkeypatch.setattr(duffel.settings, "duffel_api_key", "")
    with pytest.raises(duffel.DuffelNotConfigured):
        duffel.search_flights("DEL", "BLR", "2026-12-01")


def test_search_parses_offers(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "data": {
                    "offers": [
                        {
                            "owner": {"name": "IndiGo"},
                            "total_amount": "4500.00",
                            "total_currency": "INR",
                            "slices": [
                                {
                                    "duration": "PT2H10M",
                                    "segments": [
                                        {
                                            "departing_at": "2026-12-01T06:00:00",
                                            "arriving_at": "2026-12-01T08:10:00",
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                }
            }

    def fake_post(url, params, json, headers, timeout):
        captured.update(url=url, params=params, json=json, headers=headers)
        return FakeResp()

    monkeypatch.setattr(duffel.httpx, "post", fake_post)

    offers = duffel.search_flights("DEL", "BLR", "2026-12-01")

    assert captured["url"].endswith("/air/offer_requests")
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["data"]["slices"] == [
        {"origin": "DEL", "destination": "BLR", "departure_date": "2026-12-01"}
    ]
    assert len(offers) == 1
    assert offers[0].airline == "IndiGo"
    assert offers[0].price == "4500.00"
    assert offers[0].stops == 0


def test_search_sorts_cheapest_first(monkeypatch):
    def offer(name, amount):
        return {
            "owner": {"name": name},
            "total_amount": amount,
            "total_currency": "INR",
            "slices": [{"duration": "PT2H", "segments": [
                {"departing_at": "2026-12-01T06:00:00", "arriving_at": "2026-12-01T08:00:00"}
            ]}],
        }

    class FakeResp:
        status_code = 200

        def json(self):
            return {"data": {"offers": [
                offer("Pricey Air", "9000.00"),
                offer("Budget Air", "3000.00"),
                offer("Mid Air", "5000.00"),
            ]}}

    monkeypatch.setattr(duffel.httpx, "post", lambda *a, **kw: FakeResp())
    offers = duffel.search_flights("DEL", "BLR", "2026-12-01")

    assert [o.airline for o in offers] == ["Budget Air", "Mid Air", "Pricey Air"]


def test_search_includes_return_slice(monkeypatch):
    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"data": {"offers": []}}

    def fake_post(url, params, json, headers, timeout):
        captured.update(json=json)
        return FakeResp()

    monkeypatch.setattr(duffel.httpx, "post", fake_post)
    duffel.search_flights("DEL", "BLR", "2026-12-01", return_date="2026-12-10")

    assert len(captured["json"]["data"]["slices"]) == 2
    assert captured["json"]["data"]["slices"][1] == {
        "origin": "BLR", "destination": "DEL", "departure_date": "2026-12-10"
    }


def test_search_raises_on_api_error(monkeypatch):
    class FakeResp:
        status_code = 401
        text = "unauthorized"

    monkeypatch.setattr(duffel.httpx, "post", lambda *a, **kw: FakeResp())
    with pytest.raises(duffel.DuffelRequestFailed):
        duffel.search_flights("DEL", "BLR", "2026-12-01")
