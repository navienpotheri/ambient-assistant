from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

_ADDR_RE = re.compile(r"<([^>]+)>")
_RE_PREFIX = re.compile(r"^\s*(re|fwd|fw)\s*:\s*", re.I)


def parse_addr(raw: str) -> tuple[str, str]:
    m = _ADDR_RE.search(raw)
    if m:
        return raw[: m.start()].strip().strip('"'), m.group(1).strip().lower()
    if "@" in raw:
        return raw.split("@")[0].strip(), raw.strip().lower()
    return raw.strip(), ""


def norm_subject(subject: str) -> str:
    s = subject or ""
    while _RE_PREFIX.match(s):
        s = _RE_PREFIX.sub("", s, count=1)
    return s.strip().lower()


def first_name(name: str) -> str:
    return (name or "").split()[0] if name else ""


@dataclass
class TLEmail:
    sender: str
    recipient: str
    subject: str
    body: str
    sent_at: datetime
    is_from_owner: bool

    @property
    def sender_name(self) -> str:
        return parse_addr(self.sender)[0]

    @property
    def sender_email(self) -> str:
        return parse_addr(self.sender)[1]

    @property
    def recipient_email(self) -> str:
        return parse_addr(self.recipient)[1]

    @property
    def recipient_name(self) -> str:
        return parse_addr(self.recipient)[0]


@dataclass
class TLEvent:
    title: str
    location: str | None
    start_at: datetime
    end_at: datetime


@dataclass
class TLGoal:
    """A longer-horizon intention the user stated (see app.models.Goal) - read-only here,
    same as TLEmail/TLEvent: detectors never write to the DB, the engine does (see
    life_journey in detectors.py and _touch_goal_check_ins in engine.py)."""

    id: int
    title: str
    description: str | None
    created_at: datetime
    last_checked_at: datetime | None


@dataclass
class Timeline:
    owner_email: str
    emails: list[TLEmail] = field(default_factory=list)
    events: list[TLEvent] = field(default_factory=list)
    goals: list[TLGoal] = field(default_factory=list)

    def sorted_emails(self) -> list[TLEmail]:
        return sorted(self.emails, key=lambda e: e.sent_at)


@dataclass
class Candidate:
    kind: str
    subject_key: str
    message: str
    value: float
    evidence: str = ""
    deadline: datetime | None = None
    # When set, this candidate maps to a concrete, safe, reversible action (currently:
    # drafting an email reply - never auto-sent) that the engine can perform on the
    # user's behalf at high enough value, instead of just asking about it. See
    # app/proactivity/engine.py::_take_action and policy.py's queued_action_threshold.
    actionable: bool = False
    action: dict[str, str] | None = None  # {"to": email, "recipient_name": name, "subject": topic}


@dataclass
class Decision:
    candidate: Candidate
    disposition: str  # "nudge" | "digest" | "suppress" | "queued_action"
    reason: str


# ---- date helpers ----------------------------------------------------------

_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def _eod(d: datetime) -> datetime:
    return d.replace(hour=18, minute=0, second=0, microsecond=0)


def _on_or_after(origin: datetime, weekday: int) -> datetime:
    delta = (weekday - origin.weekday()) % 7
    return _eod(origin + timedelta(days=delta))


def find_deadline(text: str, origin: datetime) -> datetime | None:
    low = (text or "").lower()
    m = re.search(
        r"\b(?:by|before|due)\s+(?:this\s+|next\s+)?"
        r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        low,
    )
    if m:
        return _on_or_after(origin, _WEEKDAYS[m.group(1)])
    if re.search(r"\b(?:by|before)\s+tomorrow\b", low):
        return _eod(origin + timedelta(days=1))
    if re.search(r"\b(?:by|before)\s+(?:end of day|eod|today)\b", low):
        return _eod(origin)
    if re.search(r"\b(?:by|before)\s+(?:end of week|eow)\b", low):
        return _on_or_after(origin, 4)
    return None


def day_label(dt: datetime, now: datetime) -> str:
    dd = (dt.date() - now.date()).days
    if dd == 0:
        return "today"
    if dd == 1:
        return "tomorrow"
    if dd == -1:
        return "yesterday"
    if 1 < dd < 7:
        return dt.strftime("%A")
    return dt.strftime("%b %d")
