from __future__ import annotations

from app.agent import tools
from app.integrations.ignav import FlightOffer


def _offer(airline, price, date):
    return FlightOffer(
        airline=airline, price=price, currency="INR",
        departure=f"{date}T06:00:00", arrival=f"{date}T08:00:00",
        duration_minutes=120, stops=0, ignav_id=f"id-{airline}-{date}",
    )


def test_flex_dates_defaults_to_single_date():
    assert tools._flex_dates("2026-10-05", 0) == ["2026-10-05"]


def test_flex_dates_expands_symmetric_window():
    assert tools._flex_dates("2026-10-05", 2) == [
        "2026-10-03", "2026-10-04", "2026-10-05", "2026-10-06", "2026-10-07",
    ]


def test_flex_dates_caps_at_three_days():
    assert tools._flex_dates("2026-10-05", 10) == tools._flex_dates("2026-10-05", 3)


def test_search_flights_compares_across_flexible_dates_and_picks_global_cheapest(monkeypatch):
    calls = []

    def fake_search_flights(origin, destination, date, return_date, cabin_class):
        calls.append(date)
        by_date = {
            "2026-10-04": [_offer("Pricey Air", "9000", "2026-10-04")],
            "2026-10-05": [_offer("Mid Air", "5000", "2026-10-05")],
            "2026-10-06": [_offer("Budget Air", "3000", "2026-10-06")],
        }
        return by_date.get(date, [])

    monkeypatch.setattr("app.integrations.ignav.search_flights", fake_search_flights)
    monkeypatch.setattr("app.integrations.ignav.booking_links", lambda ignav_id: [])

    result = tools._search_flights({
        "origin": "DEL", "destination": "BOM", "departure_date": "2026-10-05",
        "flexible_days": 1,
    })

    assert calls == ["2026-10-04", "2026-10-05", "2026-10-06"]
    assert "Budget Air" in result.splitlines()[0]  # global cheapest surfaces first
    assert "3000" in result


def test_search_flights_skips_a_failed_date_in_the_comparison(monkeypatch):
    from app.integrations.ignav import IgnavRequestFailed

    def fake_search_flights(origin, destination, date, return_date, cabin_class):
        if date == "2026-10-04":
            raise IgnavRequestFailed("boom")
        return [_offer("Only Air", "4000", date)]

    monkeypatch.setattr("app.integrations.ignav.search_flights", fake_search_flights)
    monkeypatch.setattr("app.integrations.ignav.booking_links", lambda ignav_id: [])

    result = tools._search_flights({
        "origin": "DEL", "destination": "BOM", "departure_date": "2026-10-05",
        "flexible_days": 1,
    })

    assert "Only Air" in result
    assert "No flights found" not in result


def test_search_flights_reports_not_configured_without_trying_other_dates(monkeypatch):
    from app.integrations.ignav import IgnavNotConfigured

    calls = []

    def fake_search_flights(origin, destination, date, return_date, cabin_class):
        calls.append(date)
        raise IgnavNotConfigured("Flight search isn't set up yet - sign up at ignav.com")

    monkeypatch.setattr("app.integrations.ignav.search_flights", fake_search_flights)

    result = tools._search_flights({
        "origin": "DEL", "destination": "BOM", "departure_date": "2026-10-05",
        "flexible_days": 2,
    })

    assert "ignav.com" in result
    assert calls == ["2026-10-03"]  # returned immediately on the first date in the window
