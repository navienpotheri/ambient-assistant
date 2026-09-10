"""End-to-end check of the computer-use loop against the local mock reservation site.

Uses a scripted stand-in for Claude (no API calls) but a real headless Chromium, so it
exercises the snapshot -> action -> Playwright wiring and the mock's state transitions.
"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from pathlib import Path  # noqa: E402

from app.integrations import web_action  # noqa: E402

MOCK_URL = (Path(__file__).resolve().parent.parent / "app" / "mock" / "resy.html").as_uri()

# (element-label substring, action, value) - refs are resolved from the live snapshot.
PLAN = [
    ("area", "fill", "near 210 Bryant St, San Francisco"),
    ("find tables", "click", None),
    ("book", "click", None),
    ("date", "fill", "Thursday"),
    ("time", "fill", "7:00 PM"),
    ("party size", "fill", "2"),
    ("name", "fill", "Alex Rivera"),
    ("confirm reservation", "click", None),
]


class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class ScriptedClient:
    """Pops the plan in order; resolves each element ref from the latest snapshot text."""

    def __init__(self):
        self.messages = self
        self._step = 0

    def create(self, **kwargs):
        text = kwargs["messages"][-1]["content"]
        text = text if isinstance(text, str) else ""

        if self._step >= len(PLAN):
            code = re.search(r"(RES-\S+)", text)
            summary = f"Booked. Confirmation {code.group(1)}" if code else "done"
            return _resp("done", summary=summary)

        label, action, value = PLAN[self._step]
        self._step += 1
        ref = _ref_for(text, label)
        assert ref is not None, f"no element matching {label!r} in:\n{text}"
        return _resp(action, ref=ref, value=value)


def _resp(action, ref=None, value=None, summary=None):
    inp = {"action": action}
    if ref is not None:
        inp["ref"] = ref
    if value is not None:
        inp["value"] = value
    if summary is not None:
        inp["summary"] = summary
    return _Block(
        stop_reason="tool_use",
        content=[_Block(type="tool_use", id=f"t{action}", name="browser_action", input=inp)],
    )


def _ref_for(text: str, label: str) -> int | None:
    for line in text.splitlines():
        if line.startswith("[") and label.lower() in line.lower():
            return int(line[1 : line.index("]")])
    return None


def test_books_a_table_end_to_end():
    try:
        outcome = web_action.run_web_task(
            "Book a table for 2 on Thursday at 7pm near 210 Bryant St",
            MOCK_URL,
            client=ScriptedClient(),
            headless=True,
            max_steps=20,
        )
    except web_action.WebActionUnavailable as exc:
        pytest.skip(str(exc))
    except Exception as exc:  # noqa: BLE001 - missing browser binary, sandbox limits, etc.
        if "playwright install" in str(exc).lower() or "executable doesn't exist" in str(exc).lower():
            pytest.skip(f"Chromium not available: {exc}")
        raise

    assert "RES-7Q2K" in outcome
