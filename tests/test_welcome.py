from __future__ import annotations

from app.routes import welcome


def test_welcome_page_builds_a_native_app_deep_link_from_the_configured_number(monkeypatch):
    monkeypatch.setattr(welcome.settings, "whatsapp_display_number", "+1 555-667-2323")

    resp = welcome.welcome_page()

    assert resp.status_code == 200
    assert b"whatsapp://send?phone=15556672323&amp;text=Hi%20Caff2%21" in resp.body


def test_welcome_page_without_a_configured_number_shows_a_fallback(monkeypatch):
    monkeypatch.setattr(welcome.settings, "whatsapp_display_number", "")

    resp = welcome.welcome_page()

    assert resp.status_code == 200
    assert b"whatsapp://" not in resp.body
    assert b"WhatsApp isn't fully set up" in resp.body
