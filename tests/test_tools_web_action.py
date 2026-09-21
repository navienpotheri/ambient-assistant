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

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert "Can't do that right now" in result


def test_web_action_returns_the_outcome_for_a_completed_non_paused_task(monkeypatch, db, user):
    # Outcome text deliberately avoids the "booked" trigger words (confirm/code/res-/order/
    # ticket/ride) - this test is about the plain pass-through path, not the calendar-linking
    # behavior, which is covered separately.
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("Table is set for 7pm, party of 2."),
    )
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert result == "Table is set for 7pm, party of 2."


def test_web_action_adds_a_calendar_event_when_typesafe_confirms_a_booking(monkeypatch, db, user):
    from app.integrations import typesafe

    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("You're all set, see you at 7."),
    )
    monkeypatch.setattr(typesafe, "is_confirmed_booking", lambda outcome: True)
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert "Added" in result


def test_web_action_skips_the_calendar_when_typesafe_says_not_booked(monkeypatch, db, user):
    from app.integrations import typesafe

    # Outcome deliberately includes a keyword-heuristic trigger word ("confirm") to prove
    # TypeSafe's verdict wins over the fallback keyword match, not just over an empty string.
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("We couldn't confirm your table - the site errored out."),
    )
    monkeypatch.setattr(typesafe, "is_confirmed_booking", lambda outcome: False)
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert "Added" not in result


def test_web_action_falls_back_to_the_keyword_heuristic_when_typesafe_is_unavailable(
    monkeypatch, db, user
):
    from app.integrations import typesafe

    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("Table confirmed for 7pm."),
    )
    monkeypatch.setattr(typesafe, "is_confirmed_booking", lambda outcome: None)
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert "Added" in result  # "confirmed" matches the fallback keyword heuristic


def test_web_action_without_a_phone_reports_the_summary_as_text_when_paused(monkeypatch, db, user):
    user.phone = None
    db.commit()
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("Table held for review.", paused=True),
    )
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert result == "Table held for review."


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

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert "Sent the cart" in result
    assert sent_images and sent_images[0][0] == "+15550001111"
    assert sent_buttons and sent_buttons[0][0] == "+15550001111"
    button_id, title = sent_buttons[0][2][0]
    assert title == "Confirm & Pay"
    assert button_id.startswith("confirm_pay:")

    raw_token = button_id[len("confirm_pay:"):]
    session = get_pending_session(db, raw_token)
    assert session is not None
    assert session.task == "book a table"
    assert session.kind == "cart_review"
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

    result = run_tool("web_action", {"category": "restaurant", "task": "book a table"}, ctx)

    assert "Cart ready" in result
    assert "couldn't send" in result


def test_food_delivery_blocks_a_vague_request_before_starting_a_browser_session(monkeypatch, db, user):
    from app.models import User
    from app.integrations import typesafe

    user.phone = "+15550001111"
    stored_user = db.get(User, user.id)
    stored_user.swiggy_context_id = "ctx_existing"
    db.commit()

    monkeypatch.setattr(typesafe, "is_actionable_food_order", lambda task: False)
    run_web_task_called = []
    monkeypatch.setattr(
        web_action, "run_web_task", lambda *a, **k: run_web_task_called.append(1)
    )
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool(
        "web_action", {"category": "food_delivery", "task": "order me some food"}, ctx
    )

    assert "not specific enough" in result.lower()
    assert run_web_task_called == []


def test_food_delivery_proceeds_when_typesafe_is_unavailable(monkeypatch, db, user):
    """The gate must fail open - a down/unconfigured TypeSafe must never block a real order."""
    from app.models import User
    from app.integrations import typesafe

    user.phone = "+15550001111"
    stored_user = db.get(User, user.id)
    stored_user.swiggy_context_id = "ctx_existing"
    db.commit()

    monkeypatch.setattr(typesafe, "is_actionable_food_order", lambda task: None)
    monkeypatch.setattr(
        web_action, "run_web_task",
        lambda *a, **k: WebTaskResult("Order confirmed, code FOOD-9X."),
    )
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool(
        "web_action", {"category": "food_delivery", "task": "order pad thai"}, ctx
    )

    assert result == "Order confirmed, code FOOD-9X."


def test_food_delivery_without_a_connected_swiggy_account_starts_the_login_handoff(monkeypatch, db, user):
    user.phone = "+15550001111"
    db.commit()
    monkeypatch.setattr(
        web_action, "start_login",
        lambda start_url: WebTaskResult(
            "Log in on the page that opens, then let me know.", paused=True,
            context_id="ctx_new", provider_session_id="sess_new",
            live_view_url="https://www.browserbase.com/sessions/sess_new/debug",
        ),
    )
    run_web_task_called = []
    monkeypatch.setattr(
        web_action, "run_web_task", lambda *a, **k: run_web_task_called.append(1)
    )
    sent_buttons = []
    from app.integrations import meta_whatsapp
    monkeypatch.setattr(meta_whatsapp, "send_button_message", lambda *a, **k: sent_buttons.append(a))
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool(
        "web_action", {"category": "food_delivery", "task": "order pad thai"}, ctx
    )

    assert "not connected to swiggy" in result.lower()
    assert run_web_task_called == []  # never got to ordering
    assert sent_buttons and sent_buttons[0][0] == "+15550001111"
    button_id, title = sent_buttons[0][2][0]
    assert title == "I'm logged in"
    assert button_id.startswith("confirm_login:")

    raw_token = button_id[len("confirm_login:"):]
    session = get_pending_session(db, raw_token, kind="login")
    assert session is not None
    assert session.context_id == "ctx_new"


def test_food_delivery_with_a_connected_account_orders_directly(monkeypatch, db, user):
    from app.models import User

    user.phone = "+15550001111"
    stored_user = db.get(User, user.id)
    stored_user.swiggy_context_id = "ctx_existing"
    db.commit()

    captured = {}

    def fake_run_web_task(task, url, **kwargs):
        captured.update(task=task, url=url, kwargs=kwargs)
        return WebTaskResult("Order confirmed, code FOOD-9X.")

    monkeypatch.setattr(web_action, "run_web_task", fake_run_web_task)
    ctx = ToolContext(db=db, user_id=user.id)

    result = run_tool(
        "web_action", {"category": "food_delivery", "task": "order pad thai"}, ctx
    )

    assert result == "Order confirmed, code FOOD-9X."
    assert captured["kwargs"]["context_id"] == "ctx_existing"
    assert "swiggy.com" in captured["url"]


def test_food_delivery_includes_the_saved_address_as_the_delivery_location(monkeypatch, db, user):
    from app.models import User

    user.phone = "+15550001111"
    stored_user = db.get(User, user.id)
    stored_user.swiggy_context_id = "ctx_existing"
    stored_user.address = "221B Baker Street, London"
    db.commit()

    captured = {}

    def fake_run_web_task(task, url, **kwargs):
        captured.update(task=task)
        return WebTaskResult("Order confirmed, code FOOD-9X.")

    monkeypatch.setattr(web_action, "run_web_task", fake_run_web_task)
    ctx = ToolContext(db=db, user_id=user.id)

    run_tool("web_action", {"category": "food_delivery", "task": "order pad thai"}, ctx)

    assert "order pad thai" in captured["task"]
    assert "221B Baker Street, London" in captured["task"]


def test_food_delivery_without_a_saved_address_sends_the_task_unchanged(monkeypatch, db, user):
    from app.models import User

    user.phone = "+15550001111"
    stored_user = db.get(User, user.id)
    stored_user.swiggy_context_id = "ctx_existing"
    db.commit()
    assert stored_user.address is None

    captured = {}

    def fake_run_web_task(task, url, **kwargs):
        captured.update(task=task)
        return WebTaskResult("Order confirmed, code FOOD-9X.")

    monkeypatch.setattr(web_action, "run_web_task", fake_run_web_task)
    ctx = ToolContext(db=db, user_id=user.id)

    run_tool("web_action", {"category": "food_delivery", "task": "order pad thai"}, ctx)

    assert captured["task"] == "order pad thai"
