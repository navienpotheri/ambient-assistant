"""Public privacy policy and terms of service pages - required for the Google OAuth
consent screen's Branding page, and linked from wherever we ask a user to connect an
account. Plain static HTML, matching the style of app/routes/web.py's landing page."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

_STYLE = """
  body { font-family: -apple-system, system-ui, sans-serif; background: #0b0b0f; color: #ddd;
         margin: 0; padding: 32px 20px 80px; }
  .doc { max-width: 680px; margin: 0 auto; line-height: 1.6; }
  h1 { color: #fff; font-size: 28px; margin-bottom: 4px; }
  .updated { color: #888; font-size: 13px; margin-bottom: 32px; }
  h2 { color: #fff; font-size: 18px; margin-top: 32px; }
  p, li { color: #ccc; font-size: 15px; }
  a { color: #7c9cff; }
  .back { display: inline-block; margin-bottom: 24px; color: #7c9cff; text-decoration: none; }
"""

_PRIVACY_PAGE = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Privacy Policy</title>
<style>{_STYLE}</style>
</head>
<body>
<div class="doc">
<a class="back" href="/">&larr; Back</a>
<h1>Privacy Policy</h1>
<p class="updated">Last updated: September 15, 2026</p>

<h2>What we collect</h2>
<p>Caff2 is built around two things: your Google account and a phone number for
WhatsApp/SMS. Both are core to how the service works, not optional extras.</p>
<p>From Google sign-in, depending on what you grant access to: your Gmail (to read and, only
when you ask, draft or send messages), your Google Calendar, and - only if you use those
features - Google Docs, Sheets, Slides, and Tasks.</p>
<p>From your phone number: the number itself, and the content of messages you exchange with
us over WhatsApp, SMS, or Slack, so the assistant can hold a conversation with you there.</p>

<h2>How we use it</h2>
<p>Our goal is to provide intelligence at a personal level - an assistant that actually knows
your inbox, your calendar, and your day, instead of starting from zero every time. Concretely,
that means we may use your data to:</p>
<ul>
<li>Search your email and summarize or find things in it</li>
<li>Draft and, with your confirmation, send emails on your behalf</li>
<li>Read, create, reschedule, or cancel calendar events</li>
<li>Create and edit Google Docs, Sheets, and Slides when you ask</li>
<li>Manage your task lists and set reminders</li>
<li>Notice things worth your attention on its own - a promise you made, a deadline coming up,
a reply you're waiting on - and proactively let you know</li>
<li>Use your general location (only when you've shared it) to make suggestions more relevant</li>
<li>Help you find and book things - restaurants, flights, shopping, rides - via search and
deep links to those services</li>
</ul>

<h2>Google user data</h2>
<p>Our use and transfer of information received from Google APIs adheres to the
<a href="https://developers.google.com/terms/api-services-user-data-policy">Google API
Services User Data Policy</a>, including the Limited Use requirements. We do not use Gmail or
Calendar data to serve advertisements, and we do not use it to train general-purpose AI
models. Any AI processing of your data is done to serve you, specifically, in the moment you
asked for help.</p>

<h2>Third parties</h2>
<p>To function, your messages are processed by Anthropic (our AI provider) to generate
responses. WhatsApp/SMS messages are delivered via Twilio and/or Meta. Flight, shopping, and
ride searches are sent to Ignav, SerpApi, Uber, and Ola respectively, as needed to answer your
specific request - not your Gmail or Calendar content.</p>

<h2>Retention &amp; deletion</h2>
<p>We retain your data for as long as your account is active. You can revoke our access at
any time from your <a href="https://myaccount.google.com/permissions">Google Account
permissions page</a>, or email us to request full account deletion.</p>

<h2>Security</h2>
<p>Credentials are encrypted at rest; access is limited to what each part of the system needs
to operate.</p>

<h2>Contact</h2>
<p><a href="mailto:navien.pr@gmail.com">navien.pr@gmail.com</a></p>
</div>
</body>
</html>"""

_TERMS_PAGE = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Terms of Service</title>
<style>{_STYLE}</style>
</head>
<body>
<div class="doc">
<a class="back" href="/">&larr; Back</a>
<h1>Terms of Service</h1>
<p class="updated">Last updated: September 15, 2026</p>

<h2>1. Acceptance of Terms</h2>
<p>By signing in, connecting a phone number, or otherwise using Caff2 ("the
Service"), you agree to these Terms. If you don't agree, don't use the Service.</p>

<h2>2. What the Service Is</h2>
<p>Caff2 is a personal AI assistant, currently in private beta, reachable over
WhatsApp, SMS, and a connected web account. It's designed to act on your behalf across a
broad set of everyday tasks, including but not limited to: reading and drafting email,
managing your calendar and tasks, creating documents/spreadsheets/presentations, setting
reminders, proactively surfacing things it thinks need your attention, and helping you search
for and book flights, shopping, and rides through third-party services. The specific
capabilities may expand, change, or be removed at any time as the Service evolves.</p>

<h2>3. Eligibility</h2>
<p>You must be able to form a legally binding contract to use the Service. If you're using it
on behalf of an organization, you're representing that you have authority to bind that
organization to these Terms.</p>

<h2>4. Your Account and Connected Services</h2>
<p>Access is via Google sign-in and, optionally, a linked phone number for WhatsApp/SMS.
You're responsible for keeping access to those accounts secure - anyone who can act as you on
Google or your phone can act as you through this Service. Connecting a Google account grants
us the scopes you explicitly approve during that flow; you can review or revoke them at any
time from your Google Account settings.</p>

<h2>5. Actions Taken on Your Behalf</h2>
<p>The Service can take real-world actions when you ask it to - sending emails, creating or
canceling calendar events, editing documents. Where an action is meaningfully irreversible
(like sending an email or making a booking), the Service will seek your confirmation first,
except where you've explicitly told it to act autonomously for that kind of request. You are
responsible for reviewing what the Service proposes before confirming it.</p>

<h2>6. Third-Party Services</h2>
<p>Some features (flights, shopping, rides) work by searching third-party providers and
linking you to them to complete the transaction yourself. We are not a party to, and are not
responsible for, any transaction you complete with a third-party provider - their own terms
and policies govern that transaction, not ours.</p>

<h2>7. Acceptable Use</h2>
<p>You agree not to use the Service to violate any law, to abuse, spam, or attempt to
circumvent rate limits or security controls, to reverse-engineer the Service, or to use it in
any way that could harm other users or the Service itself. We may suspend or terminate access
for violations of this section without notice.</p>

<h2>8. Beta / Experimental Software</h2>
<p>This is beta software. Features may be incomplete, may change without notice, and may
occasionally behave incorrectly - including, rarely, taking an action you didn't intend. Do
not rely on the Service for anything where an error would cause serious harm (e.g.,
safety-critical, financial, or legal decisions) without independently verifying the
outcome.</p>

<h2>9. Disclaimer of Warranties</h2>
<p>THE SERVICE IS PROVIDED "AS IS" AND "AS AVAILABLE," WITHOUT WARRANTIES OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING WITHOUT LIMITATION WARRANTIES OF MERCHANTABILITY, FITNESS FOR A
PARTICULAR PURPOSE, OR NON-INFRINGEMENT. We do not warrant that the Service will be
uninterrupted, error-free, or secure.</p>

<h2>10. Limitation of Liability</h2>
<p>TO THE FULLEST EXTENT PERMITTED BY LAW, WE WILL NOT BE LIABLE FOR ANY INDIRECT, INCIDENTAL,
SPECIAL, CONSEQUENTIAL, OR PUNITIVE DAMAGES, OR ANY LOSS OF DATA, PROFITS, OR GOODWILL, ARISING
FROM YOUR USE OF THE SERVICE. Nothing in these Terms limits liability that cannot be limited
under applicable law.</p>

<h2>11. Indemnification</h2>
<p>You agree to indemnify and hold us harmless from any claims, damages, or expenses
(including reasonable legal fees) arising from your use of the Service or your violation of
these Terms.</p>

<h2>12. Termination</h2>
<p>You may stop using the Service at any time by revoking access and/or requesting account
deletion. We may suspend or terminate your access at our discretion, including for violations
of these Terms or to protect the integrity of the Service.</p>

<h2>13. Changes to These Terms</h2>
<p>We may update these Terms as the Service evolves. Continued use after a change constitutes
acceptance of the updated Terms. Material changes will be reflected in the "Last updated" date
above.</p>

<h2>14. Governing Law</h2>
<p>These Terms are governed by the laws of India, without regard to conflict-of-law
principles.</p>

<h2>15. Contact</h2>
<p><a href="mailto:navien.pr@gmail.com">navien.pr@gmail.com</a></p>
</div>
</body>
</html>"""


@router.get("/privacy", response_class=HTMLResponse)
def privacy_page() -> HTMLResponse:
    return HTMLResponse(_PRIVACY_PAGE)


@router.get("/terms", response_class=HTMLResponse)
def terms_page() -> HTMLResponse:
    return HTMLResponse(_TERMS_PAGE)
