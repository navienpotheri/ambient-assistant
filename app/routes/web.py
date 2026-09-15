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
         height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  a.button {{ font-size: 18px; padding: 16px 28px; border-radius: 999px; text-decoration: none;
              background: #4f7cff; color: white; font-weight: 600; }}
  a.button:active {{ background: #3a63e0; }}
  p {{ color: #aab; max-width: 420px; }}
</style>
</head>
<body>
<h1>{assistant_name}</h1>
<p>An ambient assistant with real access to your Gmail and Calendar - chat, review proactive nudges, and manage connections all in one dashboard.</p>
<a class="button" href="/oauth/google/start">Sign in with Google</a>
<p style="margin-top:32px;font-size:13px;">
  <a href="/privacy" style="color:#7c9cff;">Privacy Policy</a>
  &nbsp;&middot;&nbsp;
  <a href="/terms" style="color:#7c9cff;">Terms of Service</a>
</p>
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
