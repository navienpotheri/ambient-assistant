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
}


class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _assert_valid_pairing(messages: list[dict]) -> None:
    """Mirrors the API's own rule: an assistant tool_use must be immediately followed by
    a matching tool_result. Checked on every call so a regression fails fast in tests
    instead of surfacing as a 400 from the real API in production."""
    for i, m in enumerate(messages):
        content = m.get("content")
        if m["role"] != "assistant" or not isinstance(content, list):
            continue
        tool_use_ids = [b.id for b in content if getattr(b, "type", None) == "tool_use"]
        if not tool_use_ids:
            continue
        assert i + 1 < len(messages), f"tool_use at index {i} has no following message"
        nxt = messages[i + 1]
        assert nxt["role"] == "user", f"message after tool_use at index {i} isn't 'user'"
        nxt_content = nxt["content"]
        assert isinstance(nxt_content, list), f"message after tool_use at index {i} isn't blocks"
        result_ids = {b["tool_use_id"] for b in nxt_content if b.get("type") == "tool_result"}
        for tid in tool_use_ids:
            assert tid in result_ids, f"tool_use {tid} at index {i} has no matching tool_result"


class ScriptedClient:
    def __init__(self, plan, code):
        self.messages = self
        self._plan = list(plan)
        self._code = code
        self._i = 0

    def create(self, **kwargs):
        _assert_valid_pairing(kwargs["messages"])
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

    assert code in outcome.outcome
    assert outcome.paused is False


class FlakyThenCorrectClient(ScriptedClient):
    """Fires one deliberately-bad ref (forces a Playwright timeout on the first click) before
    resuming the real plan - exercises the failed-action path without weakening the pairing
    check, which still runs on every create() call via the parent class."""

    def __init__(self, plan, code):
        super().__init__(plan, code)
        self._forced_failure = False

    def create(self, **kwargs):
        if not self._forced_failure:
            self._forced_failure = True
            _assert_valid_pairing(kwargs["messages"])
            return self._resp("click", ref=99999)
        return super().create(**kwargs)


def test_web_action_recovers_from_a_failed_action_without_malformed_pairing():
    plan, code = PLANS["food"]
    try:
        outcome = web_action.run_web_task(
            "complete the food flow",
            _uri("food"),
            client=FlakyThenCorrectClient(plan, code),
            headless=True,
            max_steps=20,
        )
    except web_action.WebActionUnavailable as exc:
        pytest.skip(str(exc))
    except Exception as exc:  # noqa: BLE001
        if "playwright install" in str(exc).lower() or "executable doesn't exist" in str(exc).lower():
            pytest.skip(f"Chromium not available: {exc}")
        raise

    assert code in outcome.outcome


class CyclingClient(ScriptedClient):
    """Alternates forever between two refs and never converges - simulates a stuck
    oscillation (e.g. a modal that reopens on the next click) rather than a single action
    repeated in place, which is the case SYSTEM_PROMPT's own "stop after 2-3 tries"
    instruction can't reliably self-detect."""

    def __init__(self):
        super().__init__([], "")
        self._toggle = False

    def create(self, **kwargs):
        _assert_valid_pairing(kwargs["messages"])
        self._toggle = not self._toggle
        return self._resp("click", ref=(1 if self._toggle else 2))


def test_web_action_stops_a_repeating_click_cycle_before_the_step_limit():
    try:
        outcome = web_action.run_web_task(
            "complete the food flow",
            _uri("food"),
            client=CyclingClient(),
            headless=True,
            max_steps=20,
        )
    except web_action.WebActionUnavailable as exc:
        pytest.skip(str(exc))
    except Exception as exc:  # noqa: BLE001
        if "playwright install" in str(exc).lower() or "executable doesn't exist" in str(exc).lower():
            pytest.skip(f"Chromium not available: {exc}")
        raise

    assert outcome.failed is True
    assert "repeating" in outcome.outcome.lower()


def test_web_action_does_not_treat_coincidental_ref_reuse_as_a_loop():
    """Regression test for a live production bug: _SNAPSHOT_JS renumbers refs from scratch
    on every snapshot, so the same ref number can point at a completely different element
    once the page changes (confirmed live: ref 11 was the delivery-address field at step 0,
    then an unrelated search box by step 3 - matching the loop-breaker on ref alone wrongly
    flagged that as a repeat and killed a real order). Fingerprinting on (action, ref, label)
    instead of just (action, ref) should let this legitimate two-step sequence complete."""
    from playwright.sync_api import sync_playwright

    class RelabelClient:
        def __init__(self):
            self.messages = self
            self._step = 0

        def create(self, **kwargs):
            _assert_valid_pairing(kwargs["messages"])
            self._step += 1
            text = kwargs["messages"][-1]["content"]
            text = text if isinstance(text, str) else ""
            if self._step == 1:
                return ScriptedClient._resp("fill", ref=_ref_for(text, "first field"), value="hello")
            if self._step == 2:
                return ScriptedClient._resp("click", ref=_ref_for(text, "go"))
            if self._step == 3:
                # Same DOM position/ref as the very first fill, but now a different element
                # entirely - this must NOT be treated as a repeat of step 1.
                return ScriptedClient._resp("fill", ref=_ref_for(text, "second field"), value="world")
            return ScriptedClient._resp("done", summary="Done.")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.set_content(
                '<input id="a" placeholder="first field">'
                '<button id="go">go</button>'
                "<script>document.getElementById('go').onclick = () => "
                "{ document.body.innerHTML = '<input placeholder=\"second field\">'; };</script>"
            )
            result = web_action._drive(page, RelabelClient(), [], "Task: test\n\n", 10)
            browser.close()
    except web_action.WebActionUnavailable as exc:
        pytest.skip(str(exc))
    except Exception as exc:  # noqa: BLE001
        if "playwright install" in str(exc).lower() or "executable doesn't exist" in str(exc).lower():
            pytest.skip(f"Chromium not available: {exc}")
        raise

    assert result.failed is False
    assert "done" in result.outcome.lower()


def test_web_action_treats_alternating_fills_on_the_same_field_as_a_loop():
    """Regression test for a live production bug introduced by the fix above: once labels
    show the field's typed value (so the model can see its own fills actually worked), the
    label legitimately changes every time a fill succeeds - so fingerprinting the loop-breaker
    on (action, ref, label) meant alternating two different values into the SAME physical
    field (an address, then a restaurant name, back and forth) never produced a repeated
    fingerprint and the loop-breaker never tripped (confirmed live: a real run cycled the same
    field for the full 55-step budget this way). The fingerprint now uses the element's static
    `key` (placeholder/aria-label/name - never the typed value), which stays constant across
    both fills and should still catch this."""
    from playwright.sync_api import sync_playwright

    class AlternatingFillClient:
        def __init__(self):
            self.messages = self
            self._step = 0

        def create(self, **kwargs):
            _assert_valid_pairing(kwargs["messages"])
            self._step += 1
            text = kwargs["messages"][-1]["content"]
            text = text if isinstance(text, str) else ""
            ref = _ref_for(text, "delivery location")
            value = "80 Langton St" if self._step % 2 else "Writer's Cafe"
            return ScriptedClient._resp("fill", ref=ref, value=value)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.set_content('<input placeholder="delivery location">')
            result = web_action._drive(page, AlternatingFillClient(), [], "Task: test\n\n", 20)
            browser.close()
    except web_action.WebActionUnavailable as exc:
        pytest.skip(str(exc))
    except Exception as exc:  # noqa: BLE001
        if "playwright install" in str(exc).lower() or "executable doesn't exist" in str(exc).lower():
            pytest.skip(f"Chromium not available: {exc}")
        raise

    assert result.failed is True
    assert "repeating" in result.outcome.lower()


class WaitThenCorrectClient(ScriptedClient):
    """Fires one "wait" action before resuming the real plan - exercises the wait branch,
    which `continue`s straight to a fresh snapshot instead of falling through to the
    click/fill handling (wait has no ref/value)."""

    def __init__(self, plan, code):
        super().__init__(plan, code)
        self._waited = False

    def create(self, **kwargs):
        if not self._waited:
            self._waited = True
            _assert_valid_pairing(kwargs["messages"])
            return self._resp("wait")
        return super().create(**kwargs)


def test_web_action_wait_action_pauses_then_the_plan_still_completes():
    plan, code = PLANS["food"]
    try:
        outcome = web_action.run_web_task(
            "complete the food flow",
            _uri("food"),
            client=WaitThenCorrectClient(plan, code),
            headless=True,
            max_steps=20,
        )
    except web_action.WebActionUnavailable as exc:
        pytest.skip(str(exc))
    except Exception as exc:  # noqa: BLE001
        if "playwright install" in str(exc).lower() or "executable doesn't exist" in str(exc).lower():
            pytest.skip(f"Chromium not available: {exc}")
        raise

    assert code in outcome.outcome


class ReadyForReviewClient(ScriptedClient):
    """Stops with ready_for_review right after the cart is built, instead of completing
    checkout - the path the real Swiggy flow will use so the human confirms payment."""

    def create(self, **kwargs):
        _assert_valid_pairing(kwargs["messages"])
        if self._i >= len(self._plan):
            return self._resp("ready_for_review", summary="Cart ready: 1x Thai green curry.")
        return super().create(**kwargs)


def test_web_action_pauses_for_review_without_browserbase_configured():
    # food plan up to "order" (adds to cart) - stop short of the checkout-form steps so
    # ready_for_review fires right after the cart is built.
    cart_plan = PLANS["food"][0][:3]
    client = ReadyForReviewClient(cart_plan, "unused")

    result = web_action.run_web_task(
        "add thai green curry to the cart",
        _uri("food"),
        client=client,
        headless=True,
        max_steps=20,
    )

    assert result.paused is True
    assert "cart ready" in result.outcome.lower()
    # No Browserbase configured in tests - nothing to hand off, so no session ids are set
    # even though the model asked to pause.
    assert result.provider_session_id is None
    assert result.live_view_url is None


def test_confirm_and_pay_requires_browserbase():
    class _FakeSession:
        provider_session_id = "sess_123"

    with pytest.raises(web_action.WebActionUnavailable):
        web_action.confirm_and_pay(_FakeSession())


class _FakePage:
    pass


class _FakeContext:
    def __init__(self):
        self.pages = [_FakePage()]


class _FakeBrowser:
    def __init__(self):
        self.contexts = [_FakeContext()]
        self.closed = False

    def close(self):
        self.closed = True


class _FakeChromium:
    def __init__(self, browser):
        self._browser = browser

    def connect_over_cdp(self, url):
        return self._browser


class _FakePlaywrightCtx:
    def __init__(self, browser):
        self.chromium = _FakeChromium(browser)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeSessions:
    def retrieve(self, session_id):
        return _Block(id=session_id, connect_url="ws://fake")


class _FakeBrowserbaseClient:
    def __init__(self, api_key):
        self.sessions = _FakeSessions()


def _fake_confirm_pay_session(**kw):
    defaults = {
        "provider_session_id": "sess_1",
        "live_view_url": "https://browserbase.com/sessions/sess_1",
    }
    defaults.update(kw)
    return _Block(**defaults)


def test_confirm_and_pay_closes_the_browser_on_a_completed_order(monkeypatch):
    monkeypatch.setattr(web_action.settings, "browserbase_api_key", "bb_test_key")
    fake_browser = _FakeBrowser()
    monkeypatch.setattr(
        "playwright.sync_api.sync_playwright", lambda: _FakePlaywrightCtx(fake_browser)
    )
    monkeypatch.setattr("browserbase.Browserbase", _FakeBrowserbaseClient)
    monkeypatch.setattr(web_action, "_anthropic_client", lambda: object())
    monkeypatch.setattr(
        web_action, "_drive",
        lambda page, client, messages, intro, max_steps: web_action.WebTaskResult(
            "Order placed! Code FOOD-9X."
        ),
    )

    result = web_action.confirm_and_pay(_fake_confirm_pay_session())

    assert result.outcome == "Order placed! Code FOOD-9X."
    assert result.paused is False
    assert fake_browser.closed is True


def test_confirm_and_pay_leaves_the_browser_open_when_an_otp_is_needed(monkeypatch):
    monkeypatch.setattr(web_action.settings, "browserbase_api_key", "bb_test_key")
    fake_browser = _FakeBrowser()
    monkeypatch.setattr(
        "playwright.sync_api.sync_playwright", lambda: _FakePlaywrightCtx(fake_browser)
    )
    monkeypatch.setattr("browserbase.Browserbase", _FakeBrowserbaseClient)
    monkeypatch.setattr(web_action, "_anthropic_client", lambda: object())
    monkeypatch.setattr(
        web_action, "_drive",
        lambda page, client, messages, intro, max_steps: web_action.WebTaskResult(
            "Enter the OTP sent to your phone", paused=True
        ),
    )
    session = _fake_confirm_pay_session(live_view_url="https://browserbase.com/sessions/sess_1")

    result = web_action.confirm_and_pay(session)

    assert result.paused is True
    assert "Enter the OTP sent to your phone" in result.outcome
    assert fake_browser.closed is False


def test_submit_otp_reconnects_and_reports_the_outcome(monkeypatch):
    monkeypatch.setattr(web_action.settings, "browserbase_api_key", "bb_test_key")
    fake_browser = _FakeBrowser()
    monkeypatch.setattr(
        "playwright.sync_api.sync_playwright", lambda: _FakePlaywrightCtx(fake_browser)
    )
    monkeypatch.setattr("browserbase.Browserbase", _FakeBrowserbaseClient)
    monkeypatch.setattr(web_action, "_anthropic_client", lambda: object())
    captured_intro = []

    def fake_drive(page, client, messages, intro, max_steps):
        captured_intro.append(intro)
        return web_action.WebTaskResult("Order placed! Code FOOD-9X.")

    monkeypatch.setattr(web_action, "_drive", fake_drive)
    session = _fake_confirm_pay_session()

    result = web_action.submit_otp(session, "482913")

    assert result.outcome == "Order placed! Code FOOD-9X."
    assert result.paused is False
    assert fake_browser.closed is True
    assert "482913" in captured_intro[0]
