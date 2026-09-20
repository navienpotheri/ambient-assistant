"""A minimal computer-use agent: Claude drives a real browser over an accessibility snapshot.

Not screenshot-based - each step it gets a text list of the visible interactive elements
(each tagged with a numeric ref) plus the page's visible text, and returns one action.
Reliable and cheap enough for the demo; swap in a vision/GUI-grounding model later.

Two browser backends:
- Local headless Playwright (default, `settings.browserbase_api_key` empty) - a session lives
  only for the duration of one `run_web_task` call. Fine for the mock sites in tests; can't
  support a real login or a paused "review this cart" handoff, since the browser is gone the
  moment the call returns.
- Browserbase, a hosted remote browser (`settings.browserbase_api_key` set) - supports
  persistent contexts (cookies/login survive across separate calls) and stays connectable
  after `run_web_task` returns, which is what makes the login handoff and the "review the
  cart, then confirm later" flow possible. See `run_web_task`'s `context_id`/`keep_alive` and
  `confirm_and_pay` below.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from app.config import settings

log = logging.getLogger(__name__)


class WebActionUnavailable(Exception):
    pass


def _run_isolated(fn, *args, **kwargs):
    """Run fn in a brand-new OS thread that's discarded immediately after, never reused.

    Playwright's sync API pins an asyncio event loop to whatever thread starts it, and that
    loop is left "running" forever on any call we deliberately don't p.stop() (needed to keep
    a Browserbase session alive for later reconnection - see run_web_task's docstring).
    Starlette's BackgroundTasks run sync callables on a small *shared, reused* thread pool -
    if a later unrelated call landed on that same poisoned thread, Playwright would refuse to
    start with "Sync API inside the asyncio loop" (confirmed live: this is exactly how
    verify_login failed after an earlier start_login on the same request handler). A
    single-use executor guarantees every sync_playwright() call gets a fresh thread."""
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(fn, *args, **kwargs).result()


SYSTEM_PROMPT = """\
You are controlling a web browser to finish a task for the user. Each turn you receive the
current URL, the page's visible text, and a numbered list of interactive elements. Reply with
exactly one browser_action.

Rules:
- Use "fill" for text boxes (give the ref and the value), "click" for buttons and links.
- Work one step at a time. After an action the page may change; you'll get a fresh snapshot.
- If the task gives a "Deliver to:" address, set that as the site's delivery location first,
  before searching for anything - many sites won't let you search properly (or silently show
  a different section, like dine-in listings instead of delivery) until a delivery location is
  set. If a location/address prompt appears at any point, fill it in before continuing.
- If the same action (e.g. filling the same field) hasn't made progress after 2-3 tries, stop
  repeating it - call "fail" with what's blocking you instead of retrying indefinitely.
- Typing a search query or submitting a form often takes a moment before results show up. If
  you don't see the result yet, use "wait" to pause and get a fresh snapshot rather than
  guessing - never call "done" or "fail" just because the very next thing hasn't appeared yet.
- When the task is clearly complete (for example a confirmation page with a booking code) -
  not merely an action you expect will lead there - call "done" with a short summary of the
  outcome, including any confirmation code.
- If the task is to build a cart/order for the user to review before paying, do not attempt
  checkout or payment yourself - once the cart is ready, call "ready_for_review" with a short
  summary of what's in it (items, price, any coupon applied). The user completes payment
  themselves; you are done once the cart is ready.
- If you ever hit a field you cannot fill yourself - an OTP/verification code, a CVV you
  were not given, a captcha, anything that only the user could know or complete - stop and
  call "ready_for_review" with a short note of what's needed (e.g. "Enter the OTP sent to
  your phone"). Never guess, and never wait/retry hoping it resolves itself.
- If you are stuck or the task cannot be completed, call "fail" with the reason.
- Prefer the first reasonable option; do not over-optimize.
"""

ACTION_TOOL = {
    "name": "browser_action",
    "description": "Perform one action in the browser.",
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["click", "fill", "wait", "done", "ready_for_review", "fail"],
            },
            "ref": {"type": "integer", "description": "Element ref for click/fill."},
            "value": {"type": "string", "description": "Text to type for fill."},
            "summary": {"type": "string", "description": "Outcome for done/ready_for_review/fail."},
        },
        "required": ["action"],
    },
}

_SNAPSHOT_JS = """
() => {
  document.querySelectorAll('[data-aab-ref]').forEach(e => e.removeAttribute('data-aab-ref'));
  const sel = 'a,button,input:not([type=hidden]),textarea,select,[role=button]';
  const els = [...document.querySelectorAll(sel)].filter(el => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && el.offsetParent !== null;
  });
  const out = [];
  els.forEach((el, i) => {
    el.setAttribute('data-aab-ref', String(i));
    // `key` is the element's stable identity - what it IS, never what's currently typed into
    // it - used to recognize "the same field" across snapshots regardless of ref renumbering.
    // `label` is what to show the model: a typed value takes priority over the static
    // placeholder/aria-label, since those never change once a value is entered (an agent that
    // filled a field could otherwise never see whether it actually took - confirmed live, this
    // made every successful fill look identical to a failed one).
    const key = el.getAttribute('aria-label') || el.placeholder || el.name
      || el.getAttribute('title') || (el.innerText || '').trim().slice(0, 80) || '';
    const value = (el.value || '').trim();
    const label = value || key || '';
    out.push({ ref: i, tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '', label, key });
  });
  return {
    url: location.href,
    text: (document.body.innerText || '').trim().slice(0, 800),
    elements: out,
  };
}
"""


@dataclass
class WebTaskResult:
    outcome: str
    # True only for a "ready_for_review" stop - tells run_web_task to leave the browser open
    # (Browserbase mode) instead of closing it, so confirm_and_pay can resume the same page.
    paused: bool = False
    # True only for a "fail" stop - distinguishes a genuine failure from "done" without
    # string-matching the outcome text (both are non-paused).
    failed: bool = False
    provider_session_id: str | None = None
    context_id: str | None = None
    live_view_url: str | None = None
    screenshot: bytes | None = None


def _snapshot(page) -> dict:
    """Take a page snapshot, tolerating a navigation that's in flight. Playwright's
    evaluate() raises "Execution context was destroyed, most likely because of a
    navigation" if the page redirects/reloads at exactly the wrong moment - confirmed live,
    right after a "wait" action (plausibly the site's own client-side routing). One retry
    after letting the new page settle covers this instead of losing the whole task to a
    transient, recoverable timing hiccup."""
    try:
        return page.evaluate(_SNAPSHOT_JS)
    except Exception as exc:  # noqa: BLE001 - only a destroyed context is worth retrying
        if "context was destroyed" not in str(exc).lower():
            raise
        page.wait_for_load_state("domcontentloaded", timeout=10000)
        return page.evaluate(_SNAPSHOT_JS)


def _describe(state: dict) -> str:
    lines = [
        f'[{e["ref"]}] {e["tag"]}{("/" + e["type"]) if e["type"] else ""}  {e["label"]}'.rstrip()
        for e in state["elements"]
    ]
    return (
        f"URL: {state['url']}\n\n"
        f"Visible text:\n{state['text']}\n\n"
        f"Interactive elements:\n" + ("\n".join(lines) or "(none)")
    )


def _append_tool_result(messages: list[dict], tool_use_id: str, content: str) -> None:
    messages.append(
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": tool_use_id, "content": content}],
        }
    )


def _anthropic_client():
    import anthropic

    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def _live_view_url(bb, session_id: str) -> str | None:
    """The public, embeddable live-view URL for a session (SessionLiveURLs.debuggerFullscreenUrl)
    - unlike https://www.browserbase.com/sessions/{id} (the dashboard page), this one needs no
    login to *our* Browserbase account, which is what makes it safe to hand to an end user."""
    try:
        return bb.sessions.debug(session_id).debugger_fullscreen_url
    except Exception:  # noqa: BLE001 - the session itself is still usable without a live view
        log.exception("failed to fetch a live-view URL for session %s", session_id)
        return None


def _launch(p, *, context_id: str | None, headless: bool):
    """Acquire a browser+page. Returns (browser, page, context_id, provider_session_id,
    live_view_url) - the last three are None for local Playwright. `context_id` echoes back
    the input when given, or the freshly-created one when it wasn't - either way it's the id
    the caller should hang onto to reconnect later.
    """
    if not settings.browserbase_api_key:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page(viewport={"width": 1180, "height": 820})
        return browser, page, None, None, None

    from browserbase import Browserbase

    bb = Browserbase(api_key=settings.browserbase_api_key)
    if context_id is None:
        # No saved context to reconnect to - create a fresh one. The caller (a login-handoff
        # flow) is responsible for persisting the resulting id somewhere durable (e.g. on the
        # User row) once the user has actually logged in, or it's lost after this session ends.
        context_id = bb.contexts.create(project_id=settings.browserbase_project_id).id
    session_kwargs: dict = {
        "project_id": settings.browserbase_project_id,
        "browser_settings": {"context": {"id": context_id, "persist": True}},
    }
    if settings.browserbase_region:
        session_kwargs["region"] = settings.browserbase_region
    if settings.browserbase_proxy_country:
        # Every site we automate (Swiggy) is India-only and geo-blocks by IP - without this,
        # Browserbase's default egress reads as a foreign visitor and Swiggy shows "we're not
        # there yet" before the user can even reach the login form. Requires a paid plan
        # (confirmed against the real API: 402 on the free tier) - see config.py.
        session_kwargs["proxies"] = [
            {"type": "browserbase", "geolocation": {"country": settings.browserbase_proxy_country}}
        ]
    bb_session = bb.sessions.create(**session_kwargs)
    browser = p.chromium.connect_over_cdp(bb_session.connect_url)
    page = browser.contexts[0].pages[0] if browser.contexts and browser.contexts[0].pages else (
        browser.contexts[0].new_page() if browser.contexts else browser.new_page()
    )
    live_view_url = _live_view_url(bb, bb_session.id)
    return browser, page, context_id, bb_session.id, live_view_url


# How many of the most recent (snapshot, action, result) turns stay in context, beyond the
# first (which carries task_intro and is always kept). Each snapshot on a real site can be a
# few hundred tokens - without a cap, every step resends the *entire* history of every prior
# snapshot in the run, so cost grows roughly with the square of the step count, not linearly
# (a 30-step run isn't ~2x an 18-step run's cost, it's dramatically more). Older snapshots are
# rarely useful anyway once the page has moved on - the model mainly needs the current state.
_MAX_RECENT_TURNS = 5


def _drive(page, client, messages: list[dict], task_intro: str, max_steps: int) -> WebTaskResult:
    """Run the step loop against an already-open `page`, starting from `messages` (empty for
    a fresh task, or pre-seeded when resuming a session for confirm_and_pay)."""
    # A deterministic backstop against cyclical thrashing (e.g. click A, click B, wait, click
    # A, click B, wait, ...) - the model rarely notices it's repeating itself when the cycle
    # involves more than one element, so SYSTEM_PROMPT's "stop after 2-3 tries" instruction
    # alone doesn't catch it (confirmed live: a real order cycled the same two refs 6 times
    # before hitting the step limit). Tracks (action, ref) pairs across a short recent window.
    recent_actions: list[tuple] = []
    for step in range(max_steps):
        # Each complete turn is 3 messages (user snapshot, assistant tool_use, user
        # tool_result) - trim whole turns only, never split a tool_use from its tool_result,
        # or the API rejects the pairing. Always keep the first turn (it carries task_intro).
        if len(messages) > 3 + _MAX_RECENT_TURNS * 3:
            messages[:] = messages[:3] + messages[-(_MAX_RECENT_TURNS * 3):]
        state = _snapshot(page)
        if step == 0 and not messages and not state["elements"]:
            # A brand-new page occasionally snapshots before it's actually finished rendering
            # (a slow load, a flaky network hop) - one retry after a short wait is cheap and
            # avoids handing the model a bogus "nothing here" snapshot on the very first step.
            page.wait_for_timeout(2500)
            state = _snapshot(page)
        prefix = task_intro if step == 0 and not messages else ""
        desc = _describe(state)
        # Full snapshot, not just the chosen action - every prior failure needed a live
        # reconnect to see what the model was actually looking at. One line (not a multi-line
        # block) so it survives `railway logs | grep` intact.
        log.info("web_action step %s snapshot: %s", step, desc.replace("\n", " | "))
        messages.append({"role": "user", "content": prefix + desc})

        create_kwargs: dict = {
            "model": settings.web_action_model,
            "max_tokens": 800,
            # Marked cacheable for when this grows past the model's minimum cacheable size
            # (confirmed live: ~690 tokens today is under Haiku's threshold, so this is
            # currently a no-op, not a real saving - harmless either way, and free once it's
            # not) - the actual per-step savings here come from the Haiku model switch and
            # the message-history cap, not caching.
            "system": [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            "tools": [ACTION_TOOL],
            "tool_choice": {"type": "tool", "name": "browser_action"},
            "messages": messages,
        }
        if "haiku" not in settings.web_action_model:
            # Confirmed live against the real API: Haiku 4.5 rejects output_config.effort
            # outright ("This model does not support the effort parameter") - it's a
            # Sonnet/Opus-only knob, not something every model accepts.
            create_kwargs["output_config"] = {"effort": "low"}
        resp = client.messages.create(**create_kwargs)
        messages.append({"role": "assistant", "content": resp.content})

        call = next((b for b in resp.content if getattr(b, "type", None) == "tool_use"), None)
        if call is None:
            return WebTaskResult("The browser agent did not return an action.")

        act = dict(call.input)
        log.info("web_action step %s: %s", step, json.dumps(act))
        kind = act.get("action")

        if kind in ("click", "fill"):
            # Refs are just array indices into *this* snapshot's element list - _SNAPSHOT_JS
            # renumbers them from scratch every time, so "ref 11" can be a completely
            # different element next snapshot (confirmed live: ref 11 was the delivery-address
            # field at step 0, then the search box by step 3 once the page moved on - matching
            # on ref alone wrongly flagged that as a repeat and killed a legitimate order).
            # Pairing the ref with the element's *static* key (never its current value) scopes
            # the fingerprint to the actual element. Using `label` here instead was a second
            # live bug: label shows the typed value, so alternately filling the same field
            # with two different values (address, then a restaurant name, back and forth) gave
            # a different fingerprint every time and the loop-breaker never tripped - confirmed
            # live, a real run cycled the exact same field 55 steps this way.
            ref = act.get("ref")
            key = next((e["key"] for e in state["elements"] if e["ref"] == ref), None)
            fingerprint = (kind, ref, key)
            if recent_actions.count(fingerprint) >= 2:
                # This would be the 3rd time in the recent window - force a stop rather than
                # let the model spend the rest of the step budget cycling.
                _append_tool_result(messages, call.id, "ok")
                return WebTaskResult(
                    f"Stuck repeating {kind} on the same element without making progress.",
                    failed=True,
                )
            recent_actions.append(fingerprint)
            del recent_actions[:-10]

        # Every tool_use gets exactly one tool_result, appended right after we know the real
        # outcome - never a pre-emptive "ok" followed by a contradicting message if the action
        # later fails. That mismatch is what let a malformed pairing reach the API before.
        if kind in ("done", "ready_for_review", "fail"):
            _append_tool_result(messages, call.id, "ok")
            summary = act.get("summary") or ""
            if kind == "fail":
                return WebTaskResult(f"Could not finish: {summary or 'no reason given'}", failed=True)
            if kind == "done":
                return WebTaskResult(summary or "Task complete.")
            try:
                screenshot = page.screenshot(type="jpeg", quality=70)
            except Exception:  # noqa: BLE001 - the summary still gets through without one
                log.exception("failed to capture cart screenshot")
                screenshot = None
            return WebTaskResult(summary or "Ready for review.", paused=True, screenshot=screenshot)

        if kind == "wait":
            page.wait_for_timeout(2000)
            _append_tool_result(messages, call.id, "ok")
            continue

        result_text = "ok"
        loc = page.locator(f'[data-aab-ref="{act.get("ref")}"]')
        try:
            if kind == "click":
                loc.click(timeout=4000)
            elif kind == "fill":
                loc.fill(act.get("value", ""), timeout=4000)
            else:
                result_text = f"Unknown action {kind!r} - ignored."
        except Exception as exc:  # noqa: BLE001 - report back to the model next turn
            result_text = f"That action failed: {exc}"

        _append_tool_result(messages, call.id, result_text)
        page.wait_for_timeout(450)

    return WebTaskResult("Hit the step limit before finishing the task.")


def run_web_task(
    task: str,
    start_url: str,
    *,
    client=None,
    headless: bool | None = None,
    max_steps: int | None = None,
    context_id: str | None = None,
) -> WebTaskResult:
    """Drive a browser to complete `task`, starting at `start_url`. See _run_web_task_impl -
    this just runs it on a fresh, disposable thread (see _run_isolated)."""
    return _run_isolated(
        _run_web_task_impl, task, start_url,
        client=client, headless=headless, max_steps=max_steps, context_id=context_id,
    )


def _run_web_task_impl(
    task: str,
    start_url: str,
    *,
    client=None,
    headless: bool | None = None,
    max_steps: int | None = None,
    context_id: str | None = None,
) -> WebTaskResult:
    """`context_id` reconnects to a user's persistent, already-logged-in Browserbase context
    (see app/web_action_sessions.py) instead of a blank session - ignored in local-Playwright
    mode, where there's no persistence to reconnect to.

    When the model calls "ready_for_review" and Browserbase is configured, the browser is
    left open (not closed) so a later `confirm_and_pay` call can resume the same session -
    the returned WebTaskResult carries the session/context ids needed to do that. In local
    mode, or for "done"/"fail", the browser always closes before returning.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on install
        raise WebActionUnavailable(
            "Playwright isn't installed. Run: pip install playwright && python -m playwright install chromium"
        ) from exc

    client = client or _anthropic_client()
    headless = settings.web_action_headless if headless is None else headless
    max_steps = settings.web_action_max_steps if max_steps is None else max_steps
    using_browserbase = bool(settings.browserbase_api_key)

    p = sync_playwright().start()
    browser, page, resolved_context_id, provider_session_id, live_view_url = _launch(
        p, context_id=context_id, headless=headless
    )
    result: WebTaskResult | None = None
    try:
        page.goto(start_url, wait_until="domcontentloaded")
        messages: list[dict] = []
        task_intro = f"Task: {task}\nStarting URL: {start_url}\n\n"
        result = _drive(page, client, messages, task_intro, max_steps)

        if result.paused and using_browserbase:
            result.provider_session_id = provider_session_id
            result.context_id = resolved_context_id
            result.live_view_url = live_view_url
        return result
    finally:
        keep_open = result is not None and result.paused and using_browserbase
        if not keep_open:
            browser.close()
            p.stop()


def start_login(start_url: str) -> WebTaskResult:
    """Open a fresh Browserbase session on a site's own login page, for the user to log into
    themselves via the live view - no automation, Claude never drives or sees this page (the
    user's Swiggy credentials/OTP never pass through us). Returns a paused WebTaskResult
    carrying the context/session/live-view ids for the caller to persist on a WebActionSession
    (kind="login") and hand the live-view link to the user.

    The session is deliberately left open: the user finishes logging in on their own time, and
    once they say so, verify_login below reconnects to check it actually worked before
    anything is persisted - see app/web_action_sessions.py::finish_login's caller.

    Requires Browserbase - there's no one for a human to hand a local-Playwright session to.
    Runs on a fresh, disposable thread (see _run_isolated) for the same reason run_web_task
    does."""
    return _run_isolated(_start_login_impl, start_url)


def _start_login_impl(start_url: str) -> WebTaskResult:
    if not settings.browserbase_api_key:
        raise WebActionUnavailable("Connecting an account needs Browserbase to be configured.")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on install
        raise WebActionUnavailable(
            "Playwright isn't installed. Run: pip install playwright && python -m playwright install chromium"
        ) from exc

    p = sync_playwright().start()
    browser, page, context_id, provider_session_id, live_view_url = _launch(
        p, context_id=None, headless=True
    )
    page.goto(start_url, wait_until="domcontentloaded")
    # Deliberately not closed - see docstring. Local resources are released whenever this
    # process/object is garbage collected; the remote Browserbase session is unaffected
    # either way, same reasoning as the "leave it open" path in run_web_task.
    return WebTaskResult(
        "Log in on the page that opens, then let me know.",
        paused=True,
        context_id=context_id,
        provider_session_id=provider_session_id,
        live_view_url=live_view_url,
    )


def verify_login(session) -> WebTaskResult:
    """Resume a login session after the user says (via the "I'm logged in" WhatsApp button)
    that they've finished logging in manually - and actually check, rather than take their
    word for it. Success is judged the same way as any other web_action task: the model's own
    "done" call, only made once it can see a page that's actually behind login. Callers should
    check result.failed before trusting this as a real login (see
    app/web_action_sessions.py::finish_login's caller)."""
    task_intro = (
        "The user says they've just logged in manually in this same browser. Look at the "
        "current page: if it's clearly behind login (an account page, order history, a "
        "name/profile shown), call done and name what confirmed it. If it still looks like a "
        "login/OTP/verification page, call fail with what you see - do not guess or wait.\n\n"
    )
    return _reconnect_and_drive(session, task_intro)


def _reconnect_and_drive(session, task_intro: str) -> WebTaskResult:
    """Reconnect to a paused WebActionSession's Browserbase session and run one more leg of
    the drive loop. Runs on a fresh, disposable thread (see _run_isolated) - required here in
    particular, since this is the call most likely to land on a thread a prior paused
    run_web_task/start_login call left poisoned with its own permanently-"running" event loop."""
    return _run_isolated(_reconnect_and_drive_impl, session, task_intro)


def _reconnect_and_drive_impl(session, task_intro: str) -> WebTaskResult:
    """Shared by confirm_and_pay (resuming after the cart-review tap), submit_otp (resuming a
    payment OTP), and verify_login (resuming a manual login) - all are "pick up this same
    session and do one more thing" operations, just with a different task. Requires
    Browserbase; local-Playwright mode never produces a resumable session."""
    if not settings.browserbase_api_key or not session.provider_session_id:
        raise WebActionUnavailable("No resumable browser session for this order.")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on install
        raise WebActionUnavailable(
            "Playwright isn't installed. Run: pip install playwright && python -m playwright install chromium"
        ) from exc

    from browserbase import Browserbase

    client = _anthropic_client()
    max_steps = settings.web_action_max_steps

    with sync_playwright() as p:
        bb = Browserbase(api_key=settings.browserbase_api_key)
        # Reconnecting to an already-running session by id - exact SDK call to verify against
        # real Browserbase docs/account; sessions.retrieve() plus its connect_url is the
        # documented shape as of this writing.
        bb_session = bb.sessions.retrieve(session.provider_session_id)
        browser = p.chromium.connect_over_cdp(bb_session.connect_url)
        result: WebTaskResult | None = None
        try:
            page = browser.contexts[0].pages[0]
            result = _drive(page, client, [], task_intro, max_steps)
            return result
        finally:
            # Left open only when paused again (e.g. a second verification step) - closed
            # for both a real completion and an unresumable error, same as run_web_task.
            if result is None or not result.paused:
                browser.close()


def confirm_and_pay(session) -> WebTaskResult:
    """Resume after the "Confirm & Pay" WhatsApp button tap - drive checkout to completion,
    or pause again (e.g. an OTP prompt) via the same ready_for_review mechanic as the initial
    cart review. Callers should branch on the returned result.paused, not string-match the
    outcome text."""
    task_intro = (
        "Task: complete the checkout for the cart already in this browser and place "
        "the order, using whatever payment method is already available on this page "
        "(a saved card/UPI, or the site's own payment step). Call done once the order "
        "is placed, including any confirmation code shown.\n\n"
    )
    return _reconnect_and_drive(session, task_intro)


def submit_otp(session, otp: str) -> WebTaskResult:
    """Resume a session paused on an OTP/verification prompt, now that the user has replied
    with the code over WhatsApp. May pause again (a second verification step, or a fresh
    ready_for_review) - callers should handle result.paused the same way as confirm_and_pay's."""
    task_intro = (
        f"The user just provided this verification code: {otp.strip()}\n\n"
        "Enter it into the field that's waiting for it and continue. Call done once the "
        "order is placed, including any confirmation code shown - or call ready_for_review "
        "again if something else the user needs to handle comes up.\n\n"
    )
    return _reconnect_and_drive(session, task_intro)
