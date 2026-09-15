"""JSON API for the dashboard SPA. Every route requires a logged-in session - same
get_current_user dependency app/routes/web.py already uses, so the session cookie set at
login rides along automatically on same-origin fetches from the frontend.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agent.loop import handle_message, load_recent_messages
from app.auth import get_current_user
from app.db import get_db
from app.integrations.google_oauth import accounts_for_user
from app.integrations.slack import installs_for_user as slack_installs_for_user
from app.models import Reminder, User
from app.phone_link import link_phone_to_user
from app.proactivity.queries import dismiss_nudge, list_pending_nudges, list_pending_reminders
from app.ratelimit import allow

# Same cap and window as app/messaging.py's inbound-message limit - this endpoint drives
# the same expensive agent-loop path, just from the dashboard instead of a text channel.
CHAT_RATE_LIMIT = 10
CHAT_RATE_WINDOW_S = 60

router = APIRouter(prefix="/api")


# ---- chat --------------------------------------------------------------

class ChatSendRequest(BaseModel):
    text: str


class ChatSendResponse(BaseModel):
    reply: str


@router.post("/chat/send", response_model=ChatSendResponse)
def send_chat_message(
    body: ChatSendRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ChatSendResponse:
    if not allow(f"web:{user.id}", max_calls=CHAT_RATE_LIMIT, window_s=CHAT_RATE_WINDOW_S):
        raise HTTPException(status_code=429, detail="Too many messages - please slow down.")
    # Plain def, not async def - handle_message makes a synchronous Anthropic API call
    # (and possibly a Google token refresh); FastAPI runs this in a threadpool so it
    # doesn't block the event loop.
    reply = handle_message(db, user_id=user.id, text=body.text, channel="web")
    return ChatSendResponse(reply=reply)


@router.get("/chat/history")
def get_chat_history(
    limit: int = 50, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    messages = load_recent_messages(db, user.id, limit=limit)
    return {
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "text": m.text,
                "channel": m.channel,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ]
    }


# ---- proactivity ---------------------------------------------------------

@router.get("/nudges")
def get_nudges(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    nudges = list_pending_nudges(db, user.id)
    return {
        "nudges": [
            {
                "id": n.id,
                "kind": n.kind,
                "disposition": n.disposition,
                "message": n.message,
                "evidence": n.evidence,
                "value": n.value,
                "status": n.status,
                "created_at": n.created_at.isoformat(),
            }
            for n in nudges
        ]
    }


@router.post("/nudges/{nudge_id}/dismiss")
def dismiss_nudge_route(
    nudge_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    nudge = dismiss_nudge(db, user.id, nudge_id)
    if nudge is None:
        raise HTTPException(status_code=404, detail="nudge not found")
    return {"id": nudge.id, "status": nudge.status}


@router.get("/reminders")
def get_reminders(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    reminders = list_pending_reminders(db, user.id)
    return {
        "reminders": [
            {
                "id": r.id,
                "message": r.message,
                "due_at": r.due_at.isoformat(),
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in reminders
        ]
    }


class CreateReminderRequest(BaseModel):
    message: str
    due_at: datetime


@router.post("/reminders")
def create_reminder(
    body: CreateReminderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    reminder = Reminder(user_id=user.id, message=body.message, due_at=body.due_at, status="pending")
    db.add(reminder)
    db.commit()
    return {"id": reminder.id, "message": reminder.message, "due_at": reminder.due_at.isoformat()}


# ---- connections -----------------------------------------------------------

@router.get("/connections")
def get_connections(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    google_accounts = []
    for account in accounts_for_user(db, user.id):
        sync = account.sync_state
        google_accounts.append({
            "provider": "google",
            "account_email": account.account_email,
            "scopes": account.scopes.split() if account.scopes else [],
            "last_gmail_sync_at": sync.last_gmail_sync_at.isoformat()
            if sync and sync.last_gmail_sync_at else None,
            "last_calendar_sync_at": sync.last_calendar_sync_at.isoformat()
            if sync and sync.last_calendar_sync_at else None,
        })
    slack_accounts = [
        {
            "provider": "slack",
            "team_id": install.team_id,
            "team_name": install.team_name,
        }
        for install in slack_installs_for_user(db, user.id)
    ]
    return {"connections": google_accounts + slack_accounts}


@router.get("/me")
def get_me(user: User = Depends(get_current_user)) -> dict:
    return {"email": user.email}


# ---- phone linking ---------------------------------------------------------

class LinkPhoneRequest(BaseModel):
    token: str


@router.post("/phone/link")
def link_phone(
    body: LinkPhoneRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    phone, error = link_phone_to_user(db, user, body.token)
    if error == "expired":
        raise HTTPException(status_code=404, detail="This link has expired or was already used.")
    if error == "conflict":
        raise HTTPException(
            status_code=409, detail="That number is already connected to a different account."
        )
    return {"phone": phone}
