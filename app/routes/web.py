"""The web account surface: sign in, see connection status, log out.

Two pages, kept as plain HTML strings (matching app/routes/share.py's pattern) rather than
introducing a templating engine - not worth it for two pages with no loops/conditionals.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    delete_session,
    get_current_user,
    get_current_user_optional,
)
from app.config import settings
from app.db import get_db
from app.integrations.google_oauth import accounts_for_user
from app.models import User

router = APIRouter()

_LANDING_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{assistant_name}</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  a.button {{ font-size: 18px; padding: 16px 28px; border-radius: 999px; text-decoration: none;
              background: #4f7cff; color: white; font-weight: 600; }}
  a.button:active {{ background: #3a63e0; }}
  p {{ color: #aab; max-width: 420px; }}
</style>
</head>
<body>
<h1>{assistant_name}</h1>
<p>An ambient assistant with real access to your Gmail and Calendar, reachable over WhatsApp.</p>
<a class="button" href="/oauth/google/start">Sign in with Google</a>
</body>
</html>"""

_APP_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{assistant_name}</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         max-width: 480px; margin: 60px auto; padding: 0 24px; }}
  a {{ color: #4f7cff; }}
  ul {{ padding-left: 20px; color: #ddd; }}
  .muted {{ color: #aab; }}
</style>
</head>
<body>
<h1>Connected</h1>
<ul>{account_rows}</ul>
<p class="muted">Syncing your last {backfill_days} days now.</p>
<p><a href="/oauth/google/start">Connect another Google account</a></p>
<p class="muted">Phone/WhatsApp linking is coming soon - for now, use the number the team gave you.</p>
<form method="post" action="/logout"><button type="submit">Log out</button></form>
</body>
</html>"""


@router.get("/", response_class=HTMLResponse)
def landing(user: User | None = Depends(get_current_user_optional)) -> HTMLResponse | RedirectResponse:
    if user is not None:
        return RedirectResponse("/app", status_code=303)
    return HTMLResponse(_LANDING_PAGE.format(assistant_name=settings.assistant_name))


@router.get("/app", response_class=HTMLResponse)
def app_home(user: User = Depends(get_current_user), db=Depends(get_db)) -> HTMLResponse:
    accounts = accounts_for_user(db, user.id)
    rows = "".join(f"<li>{a.account_email or 'Google account'}</li>" for a in accounts)
    if not rows:
        rows = "<li>No Google account connected yet</li>"
    return HTMLResponse(
        _APP_PAGE.format(
            assistant_name=settings.assistant_name,
            account_rows=rows,
            backfill_days=settings.gmail_backfill_days,
        )
    )


@router.post("/logout")
def logout(request: Request, db=Depends(get_db)) -> RedirectResponse:
    delete_session(db, request.cookies.get(SESSION_COOKIE_NAME))
    response = RedirectResponse("/", status_code=303)
    clear_session_cookie(response)
    return response
