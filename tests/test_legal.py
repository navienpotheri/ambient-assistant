from __future__ import annotations

from app.routes.legal import privacy_page, terms_page


def test_privacy_page_renders():
    resp = privacy_page()
    body = resp.body.decode()
    assert "Privacy Policy" in body
    assert "User Data Policy" in body
    assert "serve advertisements" in body


def test_terms_page_renders():
    resp = terms_page()
    body = resp.body.decode()
    assert "Terms of Service" in body
    assert "Governing Law" in body
