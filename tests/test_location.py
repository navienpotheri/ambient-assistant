from __future__ import annotations

from app.ingest import location as loc
from app.models import LocationPing


def test_record_ping_geocodes(db, user, monkeypatch):
    monkeypatch.setattr(loc, "reverse_geocode", lambda lat, lon: ("Blue Bottle", "SoMa"))
    ping = loc.record_ping(db, user.id, lat=37.78, lon=-122.40, accuracy_m=12.0, source="shortcut")
    assert ping.place == "Blue Bottle" and ping.area == "SoMa"
    assert db.query(LocationPing).filter(LocationPing.user_id == user.id).count() == 1


def test_record_ping_survives_geocode_miss(db, user, monkeypatch):
    monkeypatch.setattr(loc, "reverse_geocode", lambda lat, lon: (None, None))
    ping = loc.record_ping(db, user.id, lat=1.0, lon=2.0, geocode=True)
    assert ping.place is None and ping.area is None
