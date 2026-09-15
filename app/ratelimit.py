"""In-memory per-key rate limiting.

Single-process deployment (Railway numReplicas: 1) - an in-memory counter is sufficient
here; no Redis needed. Guards the two paths that actually cost money per call (the agent
loop's Anthropic + Google API calls): inbound messaging and the dashboard chat endpoint.
"""

from __future__ import annotations

import threading
import time

_lock = threading.Lock()
_hits: dict[str, list[float]] = {}


def allow(key: str, *, max_calls: int, window_s: float) -> bool:
    """True if `key` is under `max_calls` within the trailing `window_s` seconds, and
    records this call as a hit. False (without recording) once over the limit, so a
    sender who backs off recovers as soon as their old hits age out of the window."""
    now = time.monotonic()
    cutoff = now - window_s
    with _lock:
        hits = [t for t in _hits.get(key, []) if t > cutoff]
        if len(hits) >= max_calls:
            _hits[key] = hits
            return False
        hits.append(now)
        _hits[key] = hits
        return True
