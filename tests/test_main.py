"""A smoke test that actually builds the FastAPI app, the way uvicorn does at boot.

Route-level tests call handler functions directly, bypassing FastAPI's own route
registration - which is exactly how a route decorator error (e.g. an ambiguous response
type FastAPI can't build a response model for) can pass 100+ tests and still crash the
app on startup. This test exists so that class of bug fails locally, not in production.
"""

from __future__ import annotations


def test_app_builds_without_error():
    import app.main

    assert app.main.app is not None
    assert len(app.main.app.routes) > 0
