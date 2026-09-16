"""A minimal computer-use agent: Claude drives a real browser over an accessibility snapshot.

Not screenshot-based - each step it gets a text list of the visible interactive elements
(each tagged with a numeric ref) plus the page's visible text, and returns one action.
Reliable and cheap enough for the demo; swap in a vision/GUI-grounding model later.
"""

from __future__ import annotations

import json
import logging

from app.config import settings

log = logging.getLogger(__name__)


class WebActionUnavailable(Exception):
    pass


SYSTEM_PROMPT = """\
You are controlling a web browser to finish a task for the user. Each turn you receive the
current URL, the page's visible text, and a numbered list of interactive elements. Reply with
exactly one browser_action.

Rules:
- Use "fill" for text boxes (give the ref and the value), "click" for buttons and links.
- Work one step at a time. After an action the page may change; you'll get a fresh snapshot.
- When the task is clearly complete (for example a confirmation page with a booking code),
  call "done" with a short summary of the outcome, including any confirmation code.
- If you are stuck or the task cannot be completed, call "fail" with the reason.
- Prefer the first reasonable option; do not over-optimize.
"""

ACTION_TOOL = {
    "name": "browser_action",
    "description": "Perform one action in the browser.",
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["click", "fill", "done", "fail"]},
            "ref": {"type": "integer", "description": "Element ref for click/fill."},
            "value": {"type": "string", "description": "Text to type for fill."},
            "summary": {"type": "string", "description": "Outcome for done/fail."},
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
    const label = el.getAttribute('aria-label') || el.placeholder || el.value
      || (el.innerText || '').trim().slice(0, 80) || el.name
      || el.getAttribute('title') || '';
    out.push({ ref: i, tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '', label });
  });
  return {
    url: location.href,
    text: (document.body.innerText || '').trim().slice(0, 800),
    elements: out,
  };
}
"""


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


def run_web_task(
    task: str,
    start_url: str,
    *,
    client=None,
    headless: bool | None = None,
    max_steps: int | None = None,
) -> str:
    """Drive a browser to complete `task`, starting at `start_url`. Returns an outcome string."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on install
        raise WebActionUnavailable(
            "Playwright isn't installed. Run: pip install playwright && python -m playwright install chromium"
        ) from exc

    client = client or _anthropic_client()
    headless = settings.web_action_headless if headless is None else headless
    max_steps = settings.web_action_max_steps if max_steps is None else max_steps

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page(viewport={"width": 1180, "height": 820})
        try:
            page.goto(start_url, wait_until="domcontentloaded")
            messages: list[dict] = []
            task_intro = f"Task: {task}\nStarting URL: {start_url}\n\n"

            for step in range(max_steps):
                state = page.evaluate(_SNAPSHOT_JS)
                prefix = task_intro if step == 0 else ""
                messages.append({"role": "user", "content": prefix + _describe(state)})

                resp = client.messages.create(
                    model=settings.anthropic_model,
                    max_tokens=800,
                    output_config={"effort": "low"},
                    system=SYSTEM_PROMPT,
                    tools=[ACTION_TOOL],
                    tool_choice={"type": "tool", "name": "browser_action"},
                    messages=messages,
                )
                messages.append({"role": "assistant", "content": resp.content})

                call = next(
                    (b for b in resp.content if getattr(b, "type", None) == "tool_use"), None
                )
                if call is None:
                    return "The browser agent did not return an action."

                act = dict(call.input)
                log.info("web_action step %s: %s", step, json.dumps(act))
                kind = act.get("action")

                # Every tool_use gets exactly one tool_result, appended right after we know
                # the real outcome - never a pre-emptive "ok" followed by a contradicting
                # message if the action later fails. That mismatch (claiming success before
                # attempting the action, then bolting on a correction) is what let a stale or
                # malformed pairing reach the API in the first place.
                result_text = "ok"
                if kind == "done":
                    _append_tool_result(messages, call.id, result_text)
                    return act.get("summary") or "Task complete."
                if kind == "fail":
                    _append_tool_result(messages, call.id, result_text)
                    return f"Could not finish: {act.get('summary') or 'no reason given'}"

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

            return "Hit the step limit before finishing the task."
        finally:
            browser.close()
