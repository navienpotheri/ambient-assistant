"""Popup page for linking a WhatsApp/SMS number to a Google-signed-in account - the tappable
link sent by app/messaging.py's onboarding reply. Same "small purpose-built page, then back
to the chat" pattern as app/routes/share.py."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.auth import get_current_user_optional
from app.db import SessionLocal
from app.phone_link import get_link_token

router = APIRouter()

_EXPIRED_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Link expired</title>
<style>
  body { font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }
</style>
</head>
<body>
<p>This link has expired or was already used. Text us again to get a new one.</p>
</body>
</html>"""

_SIGN_IN_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect your number</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  a.btn {{ font-size: 18px; padding: 16px 28px; border-radius: 999px; border: none;
           background: #4f7cff; color: white; font-weight: 600; text-decoration: none;
           margin-top: 16px; display: inline-block; }}
</style>
</head>
<body>
<p>Sign in with Google first, then reopen this link from your chat to finish connecting
<strong>{phone}</strong>.</p>
<a class="btn" href="/oauth/google/start">Sign in with Google</a>
</body>
</html>"""

_CONFIRM_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect your number</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  button {{ font-size: 18px; padding: 16px 28px; border-radius: 999px; border: none;
            background: #4f7cff; color: white; font-weight: 600; }}
  button:active {{ background: #3a63e0; }}
  #status {{ margin-top: 20px; min-height: 24px; color: #aab; }}
</style>
</head>
<body>
<p>Connect <strong>{phone}</strong> to your account?</p>
<button id="link">Yes, connect it</button>
<p style="font-size:12px;color:#888;max-width:320px;margin-top:16px;">
  By connecting, you agree to our
  <a href="/privacy" target="_blank" style="color:#7c9cff;">Privacy Policy</a> and
  <a href="/terms" target="_blank" style="color:#7c9cff;">Terms of Service</a>.
</p>
<div id="status"></div>
<script>
  const status = document.getElementById("status");
  document.getElementById("link").onclick = async () => {{
    status.textContent = "Connecting...";
    try {{
      const resp = await fetch("/api/phone/link", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        credentials: "same-origin",
        body: JSON.stringify({{token: {token!r}}}),
      }});
      const data = await resp.json();
      if (resp.ok) {{
        status.textContent = "Connected - you can go back to your chat now.";
        document.getElementById("link").disabled = true;
      }} else {{
        status.textContent = data.detail || "Something went wrong.";
      }}
    }} catch (e) {{
      status.textContent = "Failed to connect - check your connection.";
    }}
  }};
</script>
</body>
</html>"""


@router.get("/link-phone", response_class=HTMLResponse)
def link_phone_page(request: Request, token: str = "") -> HTMLResponse:
    db = SessionLocal()
    try:
        link_token = get_link_token(db, token) if token else None
        if link_token is None:
            return HTMLResponse(_EXPIRED_PAGE)

        user = get_current_user_optional(request, db)
        if user is None:
            return HTMLResponse(_SIGN_IN_PAGE.format(phone=link_token.phone))
        return HTMLResponse(_CONFIRM_PAGE.format(phone=link_token.phone, token=token))
    finally:
        db.close()
