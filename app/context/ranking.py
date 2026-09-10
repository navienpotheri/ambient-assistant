"""Lightweight query ranking over timeline email items (Gmail-operator-ish)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from app.models import TimelineItem

_FROM_RE = re.compile(r"from:(\S+)", re.I)
_NEWER_RE = re.compile(r"newer_than:(\d+)d", re.I)
_STOPWORDS = {"the", "a", "an", "to", "from", "on", "about", "did", "what", "was", "is", "for", "any"}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def rank_emails(items: list[TimelineItem], query: str, max_results: int) -> list[TimelineItem]:
    from_m = _FROM_RE.search(query)
    newer_m = _NEWER_RE.search(query)
    cleaned = _FROM_RE.sub("", _NEWER_RE.sub("", query)).lower()
    terms = [t for t in re.findall(r"[a-z0-9]+", cleaned) if t not in _STOPWORDS and len(t) > 2]

    cutoff = None
    if newer_m:
        cutoff = datetime.now(timezone.utc) - timedelta(days=int(newer_m.group(1)))

    scored: list[tuple[int, TimelineItem]] = []
    for it in items:
        who = f"{it.from_addr} {it.to_addr}".lower()
        if from_m and from_m.group(1).lower() not in who:
            continue
        if cutoff and _aware(it.occurred_at) < cutoff:
            continue
        hay = f"{who} {it.title} {it.body}".lower()
        score = sum(hay.count(t) for t in terms)
        if terms and score == 0 and not from_m:
            continue
        scored.append((score, it))

    scored.sort(key=lambda pair: (pair[0], _aware(pair[1].occurred_at)), reverse=True)
    return [it for _score, it in scored[: max(1, min(max_results, 15))]]
