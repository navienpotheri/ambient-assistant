from __future__ import annotations

from app.agent.tools import ToolContext, run_tool
from app.integrations import web_action
from app.integrations.web_action import WebTaskResult
from app.web_action_sessions import get_pending_session


def test_web_action_reports_an_unknown_category(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("web_action", {"category": "haircut", "task": "book a haircut"}, ctx)
    assert "Unknown category" in result


def test_web_action_surfaces_unavailable_playwright(monkeypatch, db, user):
    def fake_run_web_task(*a, **k):
        raise web_action.WebActionUnavailable("Playwright isn't installed.")

    monkeypatch.setattr(web_action, "run_web_task", fake_run_web_task)
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "food_delivery", "task": "order food"}, ctx)

    assert "Can't do that right now" in result


def test_web_action_returns_the_outcome_for_a_completed_non_paused_task(monkeypatch, db, user):
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("Order confirmed, code FOOD-3K9P."),
    )
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "food_delivery", "task": "order food"}, ctx)

    assert result == "Order confirmed, code FOOD-3K9P."


def test_web_action_without_a_phone_reports_the_summary_as_text_when_paused(monkeypatch, db, user):
    user.phone = None
    db.commit()
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("Cart ready: 1x pad thai.", paused=True),
    )
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "food_delivery", "task": "order food"}, ctx)

    assert result == "Cart ready: 1x pad thai."


def test_web_action_sends_a_confirm_and_pay_handoff_when_paused(monkeypatch, db, user):
    user.phone = "+15550001111"
    db.commit()
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult(
            "Cart ready: 1x pad thai.", paused=True,
            context_id="ctx1", provider_session_id="sess1",
            live_view_url="https://browserbase.com/sessions/sess1",
            screenshot=b"fake-jpeg",
        ),
    )
    sent_images, sent_buttons = [], []
    from app.integrations import meta_whatsapp
    monkeypatch.setattr(meta_whatsapp, "send_image_message", lambda *a, **k: sent_images.append(a))
    monkeypatch.setattr(meta_whatsapp, "send_button_message", lambda *a, **k: sent_buttons.append(a))
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "food_delivery", "task": "order pad thai"}, ctx)

    assert "Sent the cart" in result
    assert sent_images and sent_images[0][0] == "+15550001111"
    assert sent_buttons and sent_buttons[0][0] == "+15550001111"
    button_id, title = sent_buttons[0][2][0]
    assert title == "Confirm & Pay"
    assert button_id.startswith("confirm_pay:")

    raw_token = button_id[len("confirm_pay:"):]
    session = get_pending_session(db, raw_token)
    assert session is not None
    assert session.task == "order pad thai"
    assert session.context_id == "ctx1"
    assert session.provider_session_id == "sess1"


def test_web_action_paused_handoff_send_failure_does_not_crash_the_turn(monkeypatch, db, user):
    user.phone = "+15550001111"
    db.commit()
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("Cart ready.", paused=True),
    )
    from app.integrations import meta_whatsapp

    def boom(*a, **k):
        raise RuntimeError("graph api down")

    monkeypatch.setattr(meta_whatsapp, "send_button_message", boom)
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "food_delivery", "task": "order food"}, ctx)

    assert "Cart ready" in result
    assert "couldn't send" in result
