from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.context import ContextNotConnected, EmailHit, get_context_provider
from app.context.base import CalEvent

log = logging.getLogger(__name__)


@dataclass
class ToolContext:
    db: Session
    user_id: int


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
            "Book a restaurant table. This drives a real browser and can take up to a minute. "
            "Use only when the user clearly wants a reservation made."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "area": {"type": "string", "description": "Neighborhood or address to search near."},
                "date": {"type": "string", "description": "Day, e.g. 'Thursday' or '2026-09-17'."},
                "time": {"type": "string", "description": "e.g. '7:00 PM'."},
                "party_size": {"type": "integer", "minimum": 1, "maximum": 20},
                "name": {"type": "string", "description": "Name for the reservation."},
            },
            "required": ["area", "date", "time", "party_size"],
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


def _book_reservation(provider, tool_input: dict[str, Any]) -> str:
    from app.integrations.web_action import WebActionUnavailable, run_web_task

    area = tool_input["area"]
    date = tool_input["date"]
    time_ = tool_input["time"]
    party = int(tool_input["party_size"])
    name = tool_input.get("name") or "the user"

    task = (
        f"Book a restaurant table for {party} people near {area}, on {date} at {time_}. "
        f"Put the reservation under the name {name!r}. Pick the first reasonable restaurant."
    )
    start_url = f"{settings.public_base_url}/mock/resy"
    try:
        outcome = run_web_task(task, start_url)
    except WebActionUnavailable as exc:
        return f"Can't book right now: {exc}"

    lower = outcome.lower()
    if "confirm" in lower or "res-" in lower or "code" in lower:
        start = datetime.now(timezone.utc).replace(hour=19, minute=0, second=0, microsecond=0)
        cal = provider.add_event(
            title=f"Dinner near {area}",
            start_iso=start.isoformat(),
            end_iso=(start + timedelta(hours=2)).isoformat(),
            location=area,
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
            return _format_events(
                provider.upcoming_events(int(tool_input.get("days_ahead", 7)))
            )
        if name == "draft_email":
            return provider.create_draft(
                tool_input["to"], tool_input["subject"], tool_input["body"]
            )
        if name == "book_reservation":
            return _book_reservation(provider, tool_input)
    except ContextNotConnected as exc:
        return exc.hint
    return f"Unknown tool: {name}"
