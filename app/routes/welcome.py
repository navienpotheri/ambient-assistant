"""One-time landing page shown right after a fresh sign-up that just linked a WhatsApp
number (see app/routes/oauth.py::callback's show_welcome). Its only job is a deep link that
opens the user's own native WhatsApp app with a message pre-filled, so tapping Send is a
real user-initiated message - which is what lets Meta's WhatsApp Business API deliver our
reply at all (a business can't freely message a number that has never messaged it first,
regardless of whether we already have that number on file - see the punch list's onboarding-
gap entry).

Uses the `whatsapp://send` app scheme rather than the wa.me web redirect - wa.me falls back to
WhatsApp Web if the native app can't be reached directly (a redirect page in between, seen
live to sometimes not carry the pre-filled text through), which isn't what we want here since
everyone reaching this page is already onboarding specifically to WhatsApp. Trade-off: no
graceful fallback if WhatsApp genuinely isn't installed - acceptable for this audience.

Not shown again on later sign-ins - only oauth.py's callback links here.
"""

from __future__ import annotations

import html
import re
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import settings

router = APIRouter()

_WELCOME_MESSAGE = "Hi Caff2!"

_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>You're connected</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         min-height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  p {{ color: #aab; max-width: 380px; }}
  a.btn {{ font-size: 18px; padding: 16px 28px; border-radius: 999px; border: none;
           background: #25D366; color: #06140d; font-weight: 700; text-decoration: none;
           margin-top: 8px; display: inline-block; }}
  a.btn:active {{ background: #1ea952; }}
  a.skip {{ color: #7c9cff; font-size: 14px; margin-top: 28px; display: inline-block; }}
</style>
</head>
<body>
<h1>You're connected</h1>
<p>One last step - tap below to open WhatsApp with a message ready to go. Just hit send and
you're chatting with your assistant.</p>
<a class="btn" href="{wa_link}">Start chatting on WhatsApp</a>
<a class="skip" href="/app">Skip for now, take me to the dashboard</a>
</body>
</html>"""

_NOT_CONFIGURED_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>You're connected</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #eee;
         display: flex; flex-direction: column; align-items: center; justify-content: center;
         min-height: 100vh; margin: 0; padding: 24px; box-sizing: border-box; text-align: center; }}
  p {{ color: #aab; max-width: 380px; }}
  a.skip {{ color: #7c9cff; font-size: 16px; margin-top: 12px; display: inline-block; }}
</style>
</head>
<body>
<h1>You're connected</h1>
<p>Your number is saved. WhatsApp isn't fully set up on our end yet - we'll reach out once it is.</p>
<a class="skip" href="/app">Take me to the dashboard</a>
</body>
</html>"""


@router.get("/welcome", response_class=HTMLResponse)
def welcome_page() -> HTMLResponse:
    if not settings.whatsapp_display_number:
        return HTMLResponse(_NOT_CONFIGURED_PAGE)
    digits = re.sub(r"[^0-9]", "", settings.whatsapp_display_number)
    wa_link = f"whatsapp://send?phone={digits}&text={quote(_WELCOME_MESSAGE)}"
    return HTMLResponse(_PAGE.format(wa_link=html.escape(wa_link, quote=True)))
