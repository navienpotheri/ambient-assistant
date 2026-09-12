"""End-to-end check of the computer-use loop against the local mock sites.

Scripted stand-in for Claude (no API calls) driving a real headless Chromium, so it
exercises the snapshot -> action -> Playwright wiring and each mock's state transitions.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from app.integrations import web_action  # noqa: E402

_MOCK_DIR = Path(__file__).resolve().parent.parent / "app" / "mock"


def _uri(name: str) -> str:
    return (_MOCK_DIR / f"{name}.html").as_uri()


# (label substring, action, value) - refs resolved from the live snapshot each step.
PLANS = {
    "resy": (
        [
            ("area", "fill", "210 Bryant St"),
            ("find tables", "click", None),
            ("book", "click", None),
            ("date", "fill", "Thursday"),
            ("time", "fill", "7:00 PM"),
            ("party size", "fill", "2"),
            ("name", "fill", "Alex Rivera"),
            ("confirm reservation", "click", None),
        ],
        "RES-7Q2K",
    ),
    "food": (
        [
            ("address", "fill", "80 Langton St"),
            ("find food", "click", None),
            ("order", "click", None),
            ("dish", "fill", "thai green curry"),
            ("name", "fill", "Alex Rivera"),
            ("place order", "click", None),
        ],
        "FOOD-3K9P",
    ),
    "movies": (
        [
            ("area", "fill", "downtown"),
            ("find showtimes", "click", None),
            ("select", "click", None),
            ("seats", "fill", "2"),
            ("name", "fill", "Alex Rivera"),
            ("confirm booking", "click", None),
        ],
        "MOV-7T2X",
    ),
    "cab": (
        [
            ("pickup", "fill", "210 Bryant St"),
            ("dropoff", "fill", "SFO Airport"),
            ("find rides", "click", None),
            ("request", "click", None),
            ("name", "fill", "Alex Rivera"),
            ("request ride", "click", None),
        ],
        "RIDE-8H2M",
    ),
}


class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class ScriptedClient:
    def __init__(self, plan, code):
        self.messages = self
        self._plan = list(plan)
        self._code = code
        self._i = 0

    def create(self, **kwargs):
        text = kwargs["messages"][-1]["content"]
        text = text if isinstance(text, str) else ""
        if self._i >= len(self._plan):
            m = re.search(re.escape(self._code), text)
            return self._resp("done", summary=f"Done. {m.group(0) if m else ''}")
        label, action, value = self._plan[self._i]
        self._i += 1
        ref = _ref_for(text, label)
        assert ref is not None, f"no element matching {label!r} in:\n{text}"
        return self._resp(action, ref=ref, value=value)

    @staticmethod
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
            content=[_Block(type="tool_use", id="t", name="browser_action", input=inp)],
        )


def _ref_for(text: str, label: str) -> int | None:
    for line in text.splitlines():
        if line.startswith("[") and label.lower() in line.lower():
            return int(line[1 : line.index("]")])
    return None


@pytest.mark.parametrize("mock", list(PLANS))
def test_web_action_completes_each_mock(mock):
    plan, code = PLANS[mock]
    try:
        outcome = web_action.run_web_task(
            f"complete the {mock} flow",
            _uri(mock),
            client=ScriptedClient(plan, code),
            headless=True,
            max_steps=20,
        )
    except web_action.WebActionUnavailable as exc:
        pytest.skip(str(exc))
    except Exception as exc:  # noqa: BLE001
        if "playwright install" in str(exc).lower() or "executable doesn't exist" in str(exc).lower():
            pytest.skip(f"Chromium not available: {exc}")
        raise

    assert code in outcome
