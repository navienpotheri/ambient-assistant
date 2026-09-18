"""A clean landing page for the Swiggy login handoff. Browserbase's own live-view debug URL
is meant to be iframed into someone else's page (it's a long devtools-branded link, and opened
directly it renders a full DevTools chrome around the page) - this wraps it behind our own
domain so the WhatsApp link looks like ours and shows just the page content.
"""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.db import SessionLocal
from app.web_action_sessions import get_pending_session

router = APIRouter()

_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect Swiggy</title>
<style>
  html, body {{ margin: 0; height: 100%; background: #0b0b0f; }}
  #bar {{ font-family: -apple-system, system-ui, sans-serif; color: #eee; background: #16161d;
          padding: 12px 16px; font-size: 14px; text-align: center; }}
  iframe {{ display: block; width: 100%; height: calc(100% - 46px); border: none; }}
</style>
</head>
<body>
<div id="bar">Log into your Swiggy account below, then go back to WhatsApp and tap "I'm logged in"</div>
<iframe src="{live_view_url}"></iframe>
</body>
</html>"""

_EXPIRED_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect Swiggy</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
          display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0;
          padding: 24px; box-sizing: border-box; text-align: center; }}
</style>
</head>
<body>This link has expired - ask the assistant to connect Swiggy again.</body>
</html>"""


@router.get("/connect-swiggy", response_class=HTMLResponse)
def connect_swiggy_page(token: str = "") -> HTMLResponse:
    db = SessionLocal()
    try:
        session = get_pending_session(db, token, kind="login")
        if session is None or not session.live_view_url:
            return HTMLResponse(_EXPIRED_PAGE, status_code=404)
        return HTMLResponse(_PAGE.format(live_view_url=html.escape(session.live_view_url, quote=True)))
    finally:
        db.close()
