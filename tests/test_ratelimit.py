from __future__ import annotations

from app import ratelimit


def test_allows_up_to_max_calls_then_blocks():
    for _ in range(3):
        assert ratelimit.allow("k", max_calls=3, window_s=60) is True
    assert ratelimit.allow("k", max_calls=3, window_s=60) is False


def test_keys_are_independent():
    for _ in range(3):
        assert ratelimit.allow("a", max_calls=3, window_s=60) is True
    # "b" has made no calls yet, so it isn't affected by "a" being exhausted
    assert ratelimit.allow("b", max_calls=3, window_s=60) is True


def test_recovers_once_the_window_elapses(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])

    for _ in range(2):
        assert ratelimit.allow("k", max_calls=2, window_s=60) is True
    assert ratelimit.allow("k", max_calls=2, window_s=60) is False

    now[0] += 61  # past the window - the earlier hits age out
    assert ratelimit.allow("k", max_calls=2, window_s=60) is True
