"""Shared inbound-message handling for the SMS, Twilio-WhatsApp, and Meta-WhatsApp webhooks."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import BackgroundTasks, Request, Response
from sqlalchemy import select

from app.agent.loop import handle_message
from app.config import settings
from app.db import SessionLocal
from app.ingest.location import record_ping
from app.integrations.twilio_client import send_message as twilio_send_message
from app.integrations.twilio_client import valid_signature
from app.models import User
from app.phone_link import create_link_token
from app.ratelimit import allow
from app.users import user_for_phone

log = logging.getLogger(__name__)

TWIML_ACK = "<?xml version='1.0' encoding='UTF-8'?><Response></Response>"

# Caps a single sender's agent-loop calls (the expensive part - live Anthropic + Google
# API requests per turn), not conversation pace in general.
MESSAGE_RATE_LIMIT = 10
MESSAGE_RATE_WINDOW_S = 60
RATE_LIMIT_MESSAGE = "You're sending messages faster than I can keep up - give me a minute and try again."

ONBOARDING_MESSAGE = (
    "Thanks for reaching out - this number isn't linked to an account yet. "
    "Tap to connect it: {link}"
)


def _bare(number: str) -> str:
    return number.replace("whatsapp:", "").strip()


def send_on_channel(to: str, body: str, channel: str) -> str | None:
    """Dispatch an outbound message to the right integration for `channel`. Returns the
    provider's message id when there is one to track (meta_whatsapp only, for now - it's
    what lets a later delivery-status webhook be matched back to this specific send)."""
    if channel == "meta_whatsapp":
        from app.integrations import meta_whatsapp

        return meta_whatsapp.send_message(to, body)
    elif channel == "slack":
        from app.integrations import slack

        slack.send_message(to, body)
    else:
        twilio_send_message(to, body, channel=channel)
    return None


def process_inbound(from_raw: str, body: str, channel: str) -> None:
    """Background task: runs the agent loop and replies on the same channel. Phone-based
    channels only (sms/whatsapp/meta_whatsapp) - Slack has its own process_inbound_slack,
    since a Slack DM's identity (team_id) and reply target (channel id) aren't the same
    single value the way a phone number is for these channels."""
    from_number = _bare(from_raw)
    db = SessionLocal()
    try:
        user = user_for_phone(db, from_number)
        if user is None:
            log.info("unknown %s number %s - sending onboarding reply", channel, from_number)
            token = create_link_token(db, from_number, channel)
            link = f"{settings.public_base_url}/link-phone?token={token}"
            send_on_channel(from_number, ONBOARDING_MESSAGE.format(link=link), channel)
            return
        if not allow(f"{channel}:{from_number}", max_calls=MESSAGE_RATE_LIMIT, window_s=MESSAGE_RATE_WINDOW_S):
            log.warning("rate limit hit for %s on %s", from_number, channel)
            send_on_channel(from_number, RATE_LIMIT_MESSAGE, channel)
            return
        user.last_inbound_at = datetime.now(timezone.utc)
        db.commit()

        otp_session = _get_awaiting_otp_session(db, user.id)
        if otp_session is not None:
            # A prompt/response pair, not a fresh conversational turn - we explicitly asked
            # for a code a moment ago (see _handle_web_action_result), so this reply is
            # treated as the answer to that specific question, not routed through the
            # general agent loop where it could be misread as an unrelated request.
            send_on_channel(from_number, _submit_otp_and_report(db, otp_session, body), channel)
            return

        reply = handle_message(db, user_id=user.id, text=body, channel=channel)
        send_on_channel(from_number, reply, channel)
    except Exception:
        log.exception("failed handling %s from %s", channel, from_raw)
        send_on_channel(
            from_number, "Something went wrong on my end. Try again shortly.", channel
        )
    finally:
        db.close()


CONFIRM_PAY_PREFIX = "confirm_pay:"
CONFIRM_LOGIN_PREFIX = "confirm_login:"


def _get_awaiting_otp_session(db, user_id: int):
    from app.web_action_sessions import get_awaiting_otp_session

    return get_awaiting_otp_session(db, user_id)


def _handle_web_action_result(db, session, result) -> str:
    """Update a WebActionSession from a confirm_and_pay/submit_otp result and build the
    message to send back. `result.paused` means another prompt/response round is needed
    (e.g. a second verification step) - anything else means it's resolved, one way or
    another."""
    from app.web_action_sessions import mark_awaiting_otp

    if result.paused:
        mark_awaiting_otp(db, session)
        note = result.outcome or "One more step needed"
        return f"{note} - just reply with it here."
    session.status = "confirmed"
    session.confirmed_at = datetime.now(timezone.utc)
    db.commit()
    return result.outcome


def _submit_otp_and_report(db, session, otp_text: str) -> str:
    from app.integrations import web_action

    try:
        result = web_action.submit_otp(session, otp_text)
    except Exception:
        log.exception("submit_otp failed for session %s", session.id)
        session.status = "failed"
        db.commit()
        return "Something went wrong completing that order on my end - check Swiggy directly."
    return _handle_web_action_result(db, session, result)


def process_inbound_button(from_raw: str, button_id: str, channel: str) -> None:
    """Background task for a tapped WhatsApp Reply Button - "Confirm & Pay" (a built cart) or
    "I'm logged in" (the one-time Swiggy connect, live-view/manual). Routes straight to
    resolving the matching WebActionSession rather than through the normal agent loop, since
    this is a deterministic action tied to a specific prior session, not a fresh
    natural-language request."""
    from app.web_action_sessions import get_pending_session

    if button_id.startswith(CONFIRM_PAY_PREFIX):
        kind, prefix = "cart_review", CONFIRM_PAY_PREFIX
    elif button_id.startswith(CONFIRM_LOGIN_PREFIX):
        kind, prefix = "login", CONFIRM_LOGIN_PREFIX
    else:
        log.warning("unrecognized button id on %s: %r", channel, button_id)
        return

    from_number = _bare(from_raw)
    raw_token = button_id[len(prefix):]
    db = SessionLocal()
    try:
        user = user_for_phone(db, from_number)
        if user is None:
            return
        session = get_pending_session(db, raw_token, kind=kind)
        if session is None or session.user_id != user.id:
            send_on_channel(
                from_number,
                "That's no longer waiting on confirmation - ask me again if you still want it.",
                channel,
            )
            return
        if kind == "login":
            outcome = _verify_login_and_report(db, session, user)
        else:
            outcome = _confirm_and_pay_and_report(db, session)
        send_on_channel(from_number, outcome, channel)
    except Exception:
        log.exception("failed handling %s button from %s", channel, from_raw)
    finally:
        db.close()


def _confirm_and_pay_and_report(db, session) -> str:
    from app.integrations import web_action

    try:
        result = web_action.confirm_and_pay(session)
    except Exception:
        log.exception("confirm_and_pay failed for session %s", session.id)
        session.status = "failed"
        db.commit()
        return "Something went wrong completing that order on my end - check Swiggy directly."
    return _handle_web_action_result(db, session, result)


def _verify_login_and_report(db, session, user) -> str:
    """Handle the "I'm logged in" tap: reconnect and actually check, rather than trust the
    tap at face value (see web_action.verify_login). Only a verified, non-failed result
    persists the context onto the user - a tap that turns out to be premature or wrong just
    reports back so the user can finish logging in and try again."""
    from app.integrations import web_action
    from app.web_action_sessions import finish_login

    try:
        result = web_action.verify_login(session)
    except Exception:
        log.exception("verify_login failed for session %s", session.id)
        session.status = "failed"
        db.commit()
        return "Something went wrong confirming that Swiggy login on my end - try again shortly."
    if result.paused:
        # Shouldn't normally happen (verify_login's task has no further field to fill) - treat
        # it the same as a failure rather than leave the session in limbo.
        result = web_action.WebTaskResult(result.outcome, failed=True)
    if result.failed:
        session.status = "failed"
        db.commit()
        return "Couldn't confirm the Swiggy login - finish logging in on the page I sent, then ask me to order again."
    finish_login(db, session, user)
    return "Swiggy's connected - go ahead and ask me to order again."


def process_inbound_slack(team_id: str, channel: str, body: str) -> None:
    """Background task for Slack's Events API - routed by team_id (each workspace connects
    its own SlackInstall, unlike the phone-based channels where the sender's number is
    itself both the identity and the reply target)."""
    from app.integrations import slack as slack_integration

    db = SessionLocal()
    install = None
    try:
        install = slack_integration.install_for_team(db, team_id)
        if install is None:
            log.warning("inbound Slack event for unrecognized team %s - ignoring", team_id)
            return
        if not allow(f"slack:{team_id}", max_calls=MESSAGE_RATE_LIMIT, window_s=MESSAGE_RATE_WINDOW_S):
            log.warning("rate limit hit for Slack team %s", team_id)
            slack_integration.send_message(channel, RATE_LIMIT_MESSAGE, bot_token=install.bot_token)
            return
        user = db.get(User, install.user_id)
        if user is None:
            return
        user.last_inbound_at = datetime.now(timezone.utc)
        db.commit()
        reply = handle_message(db, user_id=user.id, text=body, channel="slack")
        slack_integration.send_message(channel, reply, bot_token=install.bot_token)
    except Exception:
        log.exception("failed handling slack event for team %s", team_id)
        try:
            if install is not None:
                slack_integration.send_message(
                    channel, "Something went wrong on my end. Try again shortly.",
                    bot_token=install.bot_token,
                )
        except Exception:
            pass
    finally:
        db.close()


def process_inbound_location(from_raw: str, lat: float, lon: float, channel: str) -> None:
    """Background task: records a shared WhatsApp location pin and acks it."""
    from_number = _bare(from_raw)
    db = SessionLocal()
    try:
        user = user_for_phone(db, from_number)
        if user is None:
            log.warning("ignoring %s location from unknown number %s", channel, from_number)
            return
        ping = record_ping(db, user.id, lat=lat, lon=lon, source=channel)
        where = ping.place or f"{lat:.4f}, {lon:.4f}"
        send_on_channel(from_number, f"Got it - noted you're near {where}.", channel)
    except Exception:
        log.exception("failed handling %s location from %s", channel, from_raw)
    finally:
        db.close()


def process_status_update(wamid: str, status: str) -> None:
    """Background task: a WhatsApp delivery-status callback (sent/delivered/read/failed)
    arriving asynchronously, possibly seconds to minutes after we sent it. Only reminders
    track their wamid today (see app/proactivity/engine.py::check_due_reminders) - a status
    for any other outbound message just has no row to match and is silently a no-op."""
    from app.models import Reminder

    db = SessionLocal()
    try:
        reminder = db.scalar(select(Reminder).where(Reminder.wamid == wamid))
        if reminder is None:
            return
        reminder.delivery_status = status
        reminder.delivery_status_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        log.exception("failed recording delivery status %r for wamid %s", status, wamid)
    finally:
        db.close()


async def twilio_webhook(request: Request, background: BackgroundTasks, channel: str) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = f"{settings.public_base_url}/webhooks/{channel}"
    signature = request.headers.get("x-twilio-signature", "")
    if not valid_signature(url, form, signature):
        log.warning("rejected %s webhook: bad signature", channel)
        return Response(status_code=403)

    background.add_task(
        process_inbound, form.get("From", ""), form.get("Body", "").strip(), channel
    )
    return Response(content=TWIML_ACK, media_type="application/xml")
