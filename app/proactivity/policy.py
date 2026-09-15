"""The 'should I actually bother them?' gate: value vs. noise, dedup, rate limit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.config import settings
from app.proactivity.types import Candidate, Decision


@dataclass
class PolicyConfig:
    nudge_threshold: float = 0.75
    digest_floor: float = 0.40
    queued_action_threshold: float = 0.85
    max_per_day: int = 3
    dedup_days: int = 7
    urgent_deadline_hours: int = 24

    @classmethod
    def from_settings(cls) -> "PolicyConfig":
        return cls(
            nudge_threshold=settings.proactivity_nudge_threshold,
            digest_floor=settings.proactivity_digest_floor,
            queued_action_threshold=settings.proactivity_queued_action_threshold,
            max_per_day=settings.proactivity_max_per_day,
            dedup_days=settings.proactivity_dedup_days,
        )


def decide(
    candidates: list[Candidate],
    *,
    now: datetime,
    sent_last_24h: int,
    cfg: PolicyConfig | None = None,
) -> list[Decision]:
    cfg = cfg or PolicyConfig.from_settings()
    budget = max(0, cfg.max_per_day - sent_last_24h)

    decisions: list[Decision] = []
    for c in sorted(candidates, key=lambda x: x.value, reverse=True):
        urgent = (
            c.deadline is not None
            and timedelta(0) <= (c.deadline - now) <= timedelta(hours=cfg.urgent_deadline_hours)
        ) or (c.deadline is not None and now >= c.deadline)

        if c.value < cfg.digest_floor and not urgent:
            decisions.append(Decision(c, "suppress", f"value {c.value:.2f} below floor"))
            continue

        wants_action = c.actionable and c.value >= cfg.queued_action_threshold
        wants_nudge = c.value >= cfg.nudge_threshold or urgent

        if wants_action and budget > 0:
            # A queued action still costs one of today's proactive touches - it results in
            # a real message to the user (informing them what got done), same as a nudge.
            budget -= 1
            decisions.append(Decision(c, "queued_action", "high-confidence actionable"))
        elif wants_nudge and budget > 0:
            budget -= 1
            decisions.append(Decision(c, "nudge", "high value" if not urgent else "deadline"))
        elif wants_nudge:
            decisions.append(Decision(c, "digest", "over daily nudge limit - held for digest"))
        else:
            decisions.append(Decision(c, "digest", f"value {c.value:.2f} - not urgent enough to buzz"))
    return decisions
