from __future__ import annotations

from app.agent.loop import _owner_address
from app.agent.tools import ToolContext, run_tool


def test_save_address_persists_to_the_user_row(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("save_address", {"address": "12 Main St, Springfield"}, ctx)

    assert "12 Main St, Springfield" in result
    db.refresh(user)
    assert user.address == "12 Main St, Springfield"


def test_save_address_overwrites_a_previous_address(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    run_tool("save_address", {"address": "old address"}, ctx)
    run_tool("save_address", {"address": "new address"}, ctx)

    db.refresh(user)
    assert user.address == "new address"


def test_save_address_rejects_an_empty_address(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("save_address", {"address": "  "}, ctx)

    assert "no address" in result.lower()
    db.refresh(user)
    assert user.address is None


def test_owner_address_prompt_context_reflects_a_saved_address(db, user):
    assert "no saved address" in _owner_address(db, user.id).lower()

    user.address = "12 Main St, Springfield"
    db.commit()

    assert "12 Main St, Springfield" in _owner_address(db, user.id)
