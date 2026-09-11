from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.context import ContextNotConnected, EmailHit, get_context_provider
from app.context.base import CalEvent
from app.memory.store import list_open_loops

log = logging.getLogger(__name__)


@dataclass
class ToolContext:
    db: Session
    user_id: int


_WEB_TASKS = {
    "book_reservation": ("mock/resy", "restaurant table"),
    "order_food": ("mock/food", "food delivery order"),
    "book_movie": ("mock/movies", "movie ticket"),
}

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "search_email",
        "description": (
            "Search the user's email. Returns matching messages with sender, date, subject "
            "and a snippet. Supports 'from:' and 'newer_than:Nd' style terms."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer", "default": 5, "minimum": 1, "maximum": 15},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_calendar",
        "description": "List the user's upcoming calendar events.",
        "input_schema": {
            "type": "object",
            "properties": {
                "days_ahead": {"type": "integer", "default": 7, "minimum": 1, "maximum": 60}
            },
        },
    },
    {
        "name": "where_is_the_user",
        "description": (
            "Get the user's most recent known location (from their phone). Use it when a "
            "request depends on where they are - 'near me', deliveries, nearby options."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_open_loops",
        "description": (
            "List persisted commitments and asks the user is tracking - things they owe "
            "someone, or are waiting to hear back on. Durable across conversations, not "
            "re-derived from scratch each time. Use for 'what am I on the hook for', "
            "'what's still open', 'what am I waiting on'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["open", "resolved", "all"],
                    "default": "open",
                }
            },
        },
    },
    {
        "name": "draft_email",
        "description": "Save a Gmail draft (never sends). For replies or new messages.",
        "input_schema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["to", "subject", "body"],
        },
    },
    {
        "name": "book_reservation",
        "description": (
            "Book a restaurant table. Drives a real browser; can take up to a minute. Use only "
            "when the user clearly wants a reservation made."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "area": {"type": "string"},
                "date": {"type": "string"},
                "time": {"type": "string"},
                "party_size": {"type": "integer", "minimum": 1, "maximum": 20},
                "name": {"type": "string"},
            },
            "required": ["area", "date", "time", "party_size"],
        },
    },
    {
        "name": "order_food",
        "description": (
            "Place a food-delivery order. Drives a real browser. Use only when the user "
            "clearly asks to order food."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "address": {"type": "string", "description": "Delivery address."},
                "craving": {"type": "string", "description": "What they want, e.g. 'thai green curry'."},
                "name": {"type": "string"},
            },
            "required": ["address", "craving"],
        },
    },
    {
        "name": "book_movie",
        "description": (
            "Book movie tickets. Drives a real browser. Use only when the user clearly asks."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "area": {"type": "string", "description": "Where to look for a cinema."},
                "title": {"type": "string", "description": "Film, or 'anything good'."},
                "date": {"type": "string"},
                "time": {"type": "string"},
                "seats": {"type": "integer", "minimum": 1, "maximum": 10},
                "name": {"type": "string"},
            },
            "required": ["area", "title", "date", "seats"],
        },
    },
]


def _format_emails(hits: list[EmailHit]) -> str:
    if not hits:
        return "No matching emails."
    return "\n\n".join(
        f"From: {h.sender}\nDate: {h.date}\nSubject: {h.subject}\n{h.snippet}" for h in hits
    )


def _format_events(events: list[CalEvent]) -> str:
    if not events:
        return "No events in that range."
    return "\n".join(
        f"- {e.start} to {e.end}: {e.title}" + (f" (@ {e.location})" if e.location else "")
        for e in events
    )


def _location(provider) -> str:
    loc = provider.latest_location()
    if loc is None:
        return (
            "No location on file. Ask the user to share their location (a WhatsApp pin, or the "
            "phone shortcut that posts to /ingest/location)."
        )
    where = loc.place or f"{loc.lat:.4f}, {loc.lon:.4f}"
    area = f", {loc.area}" if loc.area else ""
    age = datetime.now(timezone.utc) - loc.updated_at
    mins = int(age.total_seconds() // 60)
    ago = f"{mins} min ago" if mins < 90 else f"{mins // 60}h ago"
    return f"The user is near {where}{area} (updated {ago}, source: {loc.source})."


def _format_open_loops(loops: list) -> str:
    if not loops:
        return "No open loops right now."
    lines = []
    for ol in loops:
        who = ol.counterparty or "someone"
        due = f" (due {ol.deadline.date()})" if ol.deadline else ""
        lines.append(f"- {who}: {ol.message}{due}")
    return "\n".join(lines)


def _run_web_action(name: str, provider, tool_input: dict[str, Any]) -> str:
    from app.integrations.web_action import WebActionUnavailable, run_web_task

    path, label = _WEB_TASKS[name]
    start_url = f"{settings.public_base_url}/{path}"

    if name == "book_reservation":
        task = (
            f"Book a {label} for {int(tool_input['party_size'])} near {tool_input['area']} on "
            f"{tool_input['date']} at {tool_input['time']}, under the name "
            f"{tool_input.get('name') or 'the user'!r}. Pick the first reasonable option."
        )
    elif name == "order_food":
        task = (
            f"Place a {label}: {tool_input['craving']}, delivered to {tool_input['address']}, "
            f"under the name {tool_input.get('name') or 'the user'!r}. Pick the first reasonable "
            "restaurant and a standard portion."
        )
    else:  # book_movie
        task = (
            f"Book {int(tool_input['seats'])} {label}(s) for {tool_input['title']} near "
            f"{tool_input['area']} on {tool_input['date']}"
            + (f" at {tool_input['time']}" if tool_input.get("time") else "")
            + f", under the name {tool_input.get('name') or 'the user'!r}. Pick the first good showing."
        )

    try:
        outcome = run_web_task(task, start_url)
    except WebActionUnavailable as exc:
        return f"Can't do that right now: {exc}"

    lower = outcome.lower()
    booked = any(t in lower for t in ("confirm", "code", "res-", "order", "ticket"))
    if booked and name in ("book_reservation", "book_movie"):
        start = datetime.now(timezone.utc).replace(hour=19, minute=0, second=0, microsecond=0)
        title = "Dinner" if name == "book_reservation" else f"Movie: {tool_input.get('title', '')}"
        cal = provider.add_event(
            title=title.strip(),
            start_iso=start.isoformat(),
            end_iso=(start + timedelta(hours=2)).isoformat(),
            location=tool_input.get("area"),
        )
        return f"{outcome}\n{cal}"
    return outcome


def run_tool(name: str, tool_input: dict[str, Any], ctx: ToolContext) -> str:
    provider = get_context_provider(ctx.db, ctx.user_id)
    try:
        if name == "search_email":
            return _format_emails(
                provider.search_email(tool_input["query"], int(tool_input.get("max_results", 5)))
            )
        if name == "get_calendar":
            return _format_events(provider.upcoming_events(int(tool_input.get("days_ahead", 7))))
        if name == "where_is_the_user":
            return _location(provider)
        if name == "list_open_loops":
            status = tool_input.get("status", "open")
            return _format_open_loops(list_open_loops(ctx.db, ctx.user_id, status))
        if name == "draft_email":
            return provider.create_draft(
                tool_input["to"], tool_input["subject"], tool_input["body"]
            )
        if name in _WEB_TASKS:
            return _run_web_action(name, provider, tool_input)
    except ContextNotConnected as exc:
        return exc.hint
    return f"Unknown tool: {name}"
