"""The web account surface: sign in, the dashboard SPA, log out.

`/` is a single plain HTML string (matching app/routes/share.py's pattern) - not worth a
templating engine for one static login page. `/app` serves the built React dashboard
(see frontend/) - the actual multi-panel chat/proactivity/connections UI, built via
`npm run build` in frontend/ and mounted as static files in app/main.py.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from app.auth import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    delete_session,
    get_current_user,
    get_current_user_optional,
)
from app.config import settings
from app.db import get_db
from app.models import User

router = APIRouter()

_FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"

_LANDING_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{assistant_name}</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         min-height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  input[type="tel"] {{ font-size: 16px; padding: 12px 16px; border-radius: 10px; border: 1px solid #333;
              background: #16161d; color: #eee; font-family: inherit; width: 260px; max-width: 100%; }}
  input[type="tel"]::placeholder {{ color: #666; }}
  label.phone-label {{ display: block; font-size: 13px; color: #aab; margin-bottom: 20px; }}
  button.cta {{ font-size: 18px; padding: 16px 28px; border-radius: 999px; border: none;
              background: #4f7cff; color: white; font-weight: 600; cursor: pointer;
              font-family: inherit; }}
  button.cta:active {{ background: #3a63e0; }}
  button.cta:disabled {{ background: #33334a; color: #777; cursor: not-allowed; }}
  p {{ color: #aab; max-width: 420px; }}
  label.consent {{ display: flex; align-items: flex-start; gap: 8px; font-size: 13px;
                    color: #aab; max-width: 340px; text-align: left; margin: 20px auto; }}
  label.consent input {{ margin-top: 3px; flex-shrink: 0; }}
  label.consent a {{ color: #7c9cff; }}
</style>
</head>
<body>
<h1>{assistant_name}</h1>
<p>An ambient assistant with real access to your Gmail and Calendar, that you talk to over
WhatsApp - chat, review proactive nudges, and manage connections all in one dashboard.</p>
<form action="/oauth/google/start" method="get">
  <label class="phone-label">
    Your WhatsApp number (with country code)
    <div style="margin-top:8px;">
      <input type="tel" name="phone" placeholder="+91 98765 43210" required
             pattern="^\\+?[0-9 ]{{8,17}}$"
             title="Include your country code, e.g. +91 98765 43210">
    </div>
  </label>
  <label class="consent">
    <input type="checkbox" name="agree" required>
    <span>I agree to the <a href="/privacy" target="_blank">Privacy Policy</a> and
    <a href="/terms" target="_blank">Terms of Service</a>, including how my Gmail/Calendar
    data is used and that {assistant_name} may message me on the WhatsApp number above.</span>
  </label>
  <button class="cta" type="submit">Sign in with Google</button>
</form>
</body>
</html>"""


@router.get("/")
def landing(user: User | None = Depends(get_current_user_optional)) -> Response:
    if user is not None:
        return RedirectResponse("/app", status_code=303)
    return HTMLResponse(_LANDING_PAGE.format(assistant_name=settings.assistant_name))


@router.get("/app")
def app_home(user: User = Depends(get_current_user)) -> FileResponse:
    # The auth gate runs server-side before any SPA JS loads for a logged-out visit -
    # cheaper and simpler than letting the bundle load and then bounce itself. The
    # dashboard's own data (connections, chat, nudges) comes from /api/* once it's running.
    index_path = _FRONTEND_DIST / "index.html"
    if not index_path.exists():
        raise HTTPException(
            status_code=503,
            detail="dashboard build missing - run `npm run build` in frontend/",
        )
    return FileResponse(index_path)


@router.post("/logout")
def logout(request: Request, db=Depends(get_db)) -> RedirectResponse:
    delete_session(db, request.cookies.get(SESSION_COOKIE_NAME))
    response = RedirectResponse("/", status_code=303)
    clear_session_cookie(response)
    return response
