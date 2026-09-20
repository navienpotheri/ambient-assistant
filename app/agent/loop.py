from __future__ import annotations

import logging
from datetime import datetime, timezone

import anthropic
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.prompts import SYSTEM_PROMPT
from app.agent.tools import TOOLS_SPEC, ToolContext, run_tool
from app.config import settings
from app.models import Message, User

log = logging.getLogger(__name__)

MAX_TURNS = 6
HISTORY_LIMIT = 10
MAX_TOKENS = 1024

# Server-executed by Anthropic - Claude decides when to search, the API does the fetch, and
# the result lands back in the same response. No client-side tool_result round trip needed,
# so the existing tool_use-only dispatch loop below already handles it correctly untouched.
WEB_SEARCH_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3}


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def _load_history(db: Session, user_id: int) -> list[dict]:
    rows = list(
        db.scalars(
            select(Message)
            .where(Message.user_id == user_id)
            .order_by(Message.id.desc())
            .limit(HISTORY_LIMIT)
        ).all()
    )
    rows.reverse()
    return [{"role": r.role, "content": r.text} for r in rows]


def _owner_name(db: Session, user_id: int) -> str:
    user = db.get(User, user_id)
    if user and user.email:
        return user.email.split("@")[0]
    return "the user"


def _owner_address(db: Session, user_id: int) -> str:
    user = db.get(User, user_id)
    if user and user.address:
        return f"Saved address on file: {user.address}"
    return "No saved address on file yet - ask if one is needed."


def _owner_contacts(db: Session, user_id: int) -> str:
    from app.models import Contact

    contacts = list(
        db.scalars(select(Contact).where(Contact.user_id == user_id).order_by(Contact.name)).all()
    )
    if not contacts:
        return "No saved contacts yet."
    lines = []
    for c in contacts:
        details = ", ".join(
            v for v in (c.email, c.phone, c.notes) if v
        )
        lines.append(f"{c.name} ({details})" if details else c.name)
    return "Saved contacts: " + "; ".join(lines)


def load_recent_messages(db: Session, user_id: int, limit: int = 50) -> list[Message]:
    """Oldest-first, for a UI to render as a transcript - distinct from _load_history's
    newest-N-reversed window, which is an internal detail of building the model's context."""
    rows = list(
        db.scalars(
            select(Message)
            .where(Message.user_id == user_id)
            .order_by(Message.id.desc())
            .limit(limit)
        ).all()
    )
    rows.reverse()
    return rows


def handle_message(
    db: Session,
    *,
    user_id: int,
    text: str,
    channel: str = "sms",
    client: anthropic.Anthropic | None = None,
) -> str:
    """Run one inbound message through the agent loop and return the reply text."""
    client = client or _client()
    now = datetime.now(timezone.utc)
    system = SYSTEM_PROMPT.format(
        owner_name=_owner_name(db, user_id),
        today=now.strftime("%A %d %B %Y"),
        tz="UTC",
        address=_owner_address(db, user_id),
        contacts=_owner_contacts(db, user_id),
    )

    messages = _load_history(db, user_id)
    messages.append({"role": "user", "content": text})
    ctx = ToolContext(db=db, user_id=user_id)

    final_text = ""
    for _ in range(MAX_TURNS):
        resp = client.messages.create(
            model=settings.anthropic_model,
            max_tokens=MAX_TOKENS,
            # The system prompt + full tool list (~3k tokens) is identical on every one of
            # this loop's turns and across separate messages within the cache TTL - marking
            # it cacheable means only the first call in a burst pays full price.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            tools=TOOLS_SPEC + [WEB_SEARCH_TOOL],
            messages=messages,
        )
        messages.append({"role": "assistant", "content": resp.content})

        if resp.stop_reason != "tool_use":
            final_text = "".join(
                b.text for b in resp.content if getattr(b, "type", None) == "text"
            ).strip()
            break

        tool_results = []
        for block in resp.content:
            if getattr(block, "type", None) != "tool_use":
                continue
            try:
                out = run_tool(block.name, dict(block.input), ctx)
            except Exception:  # noqa: BLE001 - surface as a tool error, keep the loop alive
                log.exception("tool %s failed", block.name)
                out = (
                    f"The {block.name} tool hit an error. Tell the user you could not "
                    "complete that part."
                )
            tool_results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": out}
            )
        messages.append({"role": "user", "content": tool_results})
    else:
        final_text = "I got stuck working on that - try rephrasing?"

    final_text = final_text or "Done."

    db.add(Message(user_id=user_id, role="user", text=text, channel=channel))
    db.add(Message(user_id=user_id, role="assistant", text=final_text, channel=channel))
    db.commit()
    return final_text
