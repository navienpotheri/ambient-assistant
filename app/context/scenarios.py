"""Synthetic inbox + calendar for the demo. Dates are relative to now so it stays fresh."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

OWNER = "you@example.com"


def demo_scenario(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def ago(days: float, hour: int = 9, minute: int = 0) -> datetime:
        return (now - timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)

    def day_at(offset: int, hour: int, minute: int = 0) -> datetime:
        return midnight + timedelta(days=offset, hours=hour, minutes=minute)

    emails = [
        {
            "sender": "Priya Nair <priya@halcyon.studio>",
            "recipient": OWNER,
            "subject": "Revised SOW before our call",
            "body": (
                "Hi - ahead of our call next week I need the revised SOW with the updated "
                "scope and the new timeline. Once I have that I can get sign-off on our side. "
                "My office is at 210 Bryant St, San Francisco if it's easier to meet in person.\n\n"
                "Priya Nair | Halcyon Studio"
            ),
            "sent_at": ago(5, 14, 20),
            "is_from_owner": False,
        },
        {
            "sender": "Priya Nair <priya@halcyon.studio>",
            "recipient": OWNER,
            "subject": "Intro + scoping",
            "body": (
                "Great meeting you today. Sending over the brief - let's find time next week "
                "to walk through scope and budget."
            ),
            "sent_at": ago(12, 10, 5),
            "is_from_owner": False,
        },
        {
            "sender": OWNER,
            "recipient": "Sam Okafor <sam@northwind.co>",
            "subject": "Deck for the board",
            "body": (
                "Thanks Sam. I'll get you the revised deck by Friday - promise. It'll have the "
                "updated revenue slide and the hiring plan."
            ),
            "sent_at": ago(3, 17, 40),
            "is_from_owner": True,
        },
        {
            "sender": "Sam Okafor <sam@northwind.co>",
            "recipient": OWNER,
            "subject": "Re: Deck for the board",
            "body": "Any update on the deck? Board packet goes out Monday so I need it Friday latest.",
            "sent_at": ago(1, 11, 15),
            "is_from_owner": False,
        },
        {
            "sender": "Bryant Street Properties <office@bryantst.example>",
            "recipient": OWNER,
            "subject": "Signed lease renewal",
            "body": (
                "Reminder: please send the signed lease renewal by Friday so we can process it "
                "before the current term ends."
            ),
            "sent_at": ago(2, 9, 0),
            "is_from_owner": False,
        },
        {
            "sender": "Delta Air Lines <confirmation@delta.example>",
            "recipient": OWNER,
            "subject": "Your flight confirmation - DL1234",
            "body": (
                "You're confirmed: DL1234, SFO to JFK, departing Wednesday 08:00, arriving 16:35. "
                "Confirmation code JHTQ2P."
            ),
            "sent_at": ago(6, 7, 30),
            "is_from_owner": False,
        },
        {
            "sender": "Mom <mom@family.example>",
            "recipient": OWNER,
            "subject": "call me when you can",
            "body": "Nothing urgent - just haven't heard from you in a couple weeks. Love you.",
            "sent_at": ago(4, 19, 0),
            "is_from_owner": False,
        },
        {
            "sender": "The Standup <news@thestandup.example>",
            "recipient": OWNER,
            "subject": "5 things in tech this morning",
            "body": "Today: funding rounds, a chip delay, and why everyone is talking about agents.",
            "sent_at": ago(0, 6, 45),
            "is_from_owner": False,
        },
    ]

    events = [
        {
            "title": "Standup",
            "location": None,
            "start_at": day_at(1, 9, 0),
            "end_at": day_at(1, 9, 30),
        },
        {
            "title": "Focus block - do not schedule",
            "location": None,
            "start_at": day_at(4, 12, 0),
            "end_at": day_at(4, 14, 0),
        },
        {
            "title": "Call with Priya (Halcyon)",
            "location": "Phone",
            "start_at": day_at(4, 16, 0),
            "end_at": day_at(4, 16, 30),
        },
        {
            "title": "1:1 with Sam",
            "location": None,
            "start_at": day_at(5, 9, 0),
            "end_at": day_at(5, 10, 0),
        },
        {
            "title": "Travel: SFO -> JFK (DL1234)",
            "location": "SFO",
            "start_at": day_at(6, 8, 0),
            "end_at": day_at(6, 17, 0),
        },
        {
            "title": "Board prep",
            "location": None,
            "start_at": day_at(8, 15, 0),
            "end_at": day_at(8, 16, 0),
        },
    ]

    return {"emails": emails, "events": events}
