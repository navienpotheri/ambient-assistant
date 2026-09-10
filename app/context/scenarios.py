"""Synthetic timeline for the demo. Dates are relative to now so it stays fresh.

Rows are shaped for TimelineItem (source='seed').
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

OWNER = "you@example.com"


def demo_items(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def ago(days: float, hour: int = 9, minute: int = 0) -> datetime:
        return (now - timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)

    def day_at(offset: int, hour: int, minute: int = 0) -> datetime:
        return midnight + timedelta(days=offset, hours=hour, minutes=minute)

    def email(eid, frm, to, subject, body, when, from_owner=False):
        return {
            "source": "seed",
            "external_id": eid,
            "kind": "email",
            "title": subject,
            "body": body,
            "from_addr": frm,
            "to_addr": to,
            "is_from_owner": from_owner,
            "location": None,
            "occurred_at": when,
            "data": {},
        }

    def event(eid, title, start, end, location=None):
        return {
            "source": "seed",
            "external_id": eid,
            "kind": "event",
            "title": title,
            "body": "",
            "from_addr": OWNER,
            "to_addr": "",
            "is_from_owner": True,
            "location": location,
            "occurred_at": start,
            "data": {"end": end.isoformat()},
        }

    return [
        email(
            "seed-priya-sow",
            "Priya Nair <priya@halcyon.studio>",
            OWNER,
            "Revised SOW before our call",
            "Hi - ahead of our call next week I need the revised SOW with the updated scope and "
            "the new timeline. My office is at 210 Bryant St, San Francisco if it's easier to "
            "meet in person.\n\nPriya Nair | Halcyon Studio",
            ago(5, 14, 20),
        ),
        email(
            "seed-priya-intro",
            "Priya Nair <priya@halcyon.studio>",
            OWNER,
            "Intro + scoping",
            "Great meeting you today. Sending the brief - let's find time next week to walk "
            "through scope and budget.",
            ago(12, 10, 5),
        ),
        email(
            "seed-deck-owner",
            OWNER,
            "Sam Okafor <sam@northwind.co>",
            "Deck for the board",
            "Thanks Sam. I'll get you the revised deck by Friday - promise. Updated revenue "
            "slide and the hiring plan.",
            ago(3, 17, 40),
            from_owner=True,
        ),
        email(
            "seed-deck-sam",
            "Sam Okafor <sam@northwind.co>",
            OWNER,
            "Re: Deck for the board",
            "Any update on the deck? Board packet goes out Monday so I need it Friday latest.",
            ago(1, 11, 15),
        ),
        email(
            "seed-lease",
            "Bryant Street Properties <office@bryantst.example>",
            OWNER,
            "Signed lease renewal",
            "Reminder: please send the signed lease renewal by Friday so we can process it "
            "before the current term ends.",
            ago(2, 9, 0),
        ),
        email(
            "seed-flight",
            "Delta Air Lines <confirmation@delta.example>",
            OWNER,
            "Your flight confirmation - DL1234",
            "You're confirmed: DL1234, SFO to JFK, departing Wednesday 08:00, arriving 16:35. "
            "Confirmation code JHTQ2P.",
            ago(6, 7, 30),
        ),
        email(
            "seed-mom",
            "Mom <mom@family.example>",
            OWNER,
            "call me when you can",
            "Nothing urgent - just haven't heard from you in a couple weeks. Love you.",
            ago(4, 19, 0),
        ),
        email(
            "seed-news",
            "The Standup <news@thestandup.example>",
            OWNER,
            "5 things in tech this morning",
            "Today: funding rounds, a chip delay, and why everyone is talking about agents.",
            ago(0, 6, 45),
        ),
        event("seed-standup", "Standup", day_at(1, 9, 0), day_at(1, 9, 30)),
        event("seed-focus", "Focus block - do not schedule", day_at(4, 12, 0), day_at(4, 14, 0)),
        event("seed-priya-call", "Call with Priya (Halcyon)", day_at(4, 16, 0), day_at(4, 16, 30), "Phone"),
        event("seed-sam-1v1", "1:1 with Sam", day_at(5, 9, 0), day_at(5, 10, 0)),
        event("seed-travel", "Travel: SFO -> JFK (DL1234)", day_at(6, 8, 0), day_at(6, 17, 0), "SFO"),
        event("seed-board-prep", "Board prep", day_at(8, 15, 0), day_at(8, 16, 0)),
    ]
