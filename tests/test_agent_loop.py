from __future__ import annotations

from types import SimpleNamespace

from app.agent import loop as loop_mod
from app.models import Message


class _Block(SimpleNamespace):
    pass


class _FakeMessages:
    def __init__(self, script: list) -> None:
        self._script = list(script)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._script.pop(0)


class FakeClient:
    def __init__(self, script: list) -> None:
        self.messages = _FakeMessages(script)


def test_loop_calls_tool_then_answers(db, user, monkeypatch):
    seen = {}

    def fake_run_tool(name, tool_input, ctx):
        seen["name"] = name
        seen["input"] = tool_input
        return "No events in the next 7 days."

    monkeypatch.setattr(loop_mod, "run_tool", fake_run_tool)

    script = [
        SimpleNamespace(
            stop_reason="tool_use",
            content=[
                _Block(type="tool_use", id="t1", name="get_calendar", input={"days_ahead": 7})
            ],
        ),
        SimpleNamespace(
            stop_reason="end_turn",
            content=[_Block(type="text", text="You're clear all week.")],
        ),
    ]

    reply = loop_mod.handle_message(
        db, user_id=user.id, text="what's on my calendar?", client=FakeClient(script)
    )

    assert reply == "You're clear all week."
    assert seen["name"] == "get_calendar"
    assert db.query(Message).count() == 2  # user + assistant persisted


def test_loop_includes_web_search_tool(db, user):
    script = [SimpleNamespace(stop_reason="end_turn", content=[_Block(type="text", text="Hey.")])]
    client = FakeClient(script)
    loop_mod.handle_message(db, user_id=user.id, text="hi", client=client)
    tools_sent = client.messages.calls[0]["tools"]
    assert loop_mod.WEB_SEARCH_TOOL in tools_sent


def test_loop_answers_without_tools(db, user):
    script = [
        SimpleNamespace(
            stop_reason="end_turn", content=[_Block(type="text", text="Hey.")]
        )
    ]
    reply = loop_mod.handle_message(
        db, user_id=user.id, text="hi", client=FakeClient(script)
    )
    assert reply == "Hey."


def test_loop_gives_up_after_max_turns(db, user, monkeypatch):
    monkeypatch.setattr(loop_mod, "run_tool", lambda *a, **k: "still working")
    tool_turn = SimpleNamespace(
        stop_reason="tool_use",
        content=[_Block(type="tool_use", id="t", name="get_calendar", input={})],
    )
    reply = loop_mod.handle_message(
        db,
        user_id=user.id,
        text="loop forever",
        client=FakeClient([tool_turn] * loop_mod.MAX_TURNS),
    )
    assert "stuck" in reply.lower()
