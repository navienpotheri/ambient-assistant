from __future__ import annotations

from app.agent.tools import ToolContext, run_tool


def test_save_goal_persists_a_new_goal(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool(
        "save_goal", {"title": "Get back into shape", "description": "gym 3x a week"}, ctx
    )

    assert "Get back into shape" in result
    listing = run_tool("list_goals", {}, ctx)
    assert "Get back into shape" in listing
    assert "[active]" in listing


def test_save_goal_updates_the_same_goal_instead_of_duplicating(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    run_tool("save_goal", {"title": "Learn Spanish"}, ctx)
    run_tool("save_goal", {"title": "learn spanish", "description": "30 min a day"}, ctx)

    listing = run_tool("list_goals", {"status": "all"}, ctx)
    assert listing.count("Learn Spanish") == 1
    assert "30 min a day" in listing


def test_save_goal_rejects_an_empty_title(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("save_goal", {"title": "  "}, ctx)

    assert "no goal title" in result.lower()
    assert run_tool("list_goals", {"status": "all"}, ctx) == "No goals."


def test_list_goals_defaults_to_active_only(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    run_tool("save_goal", {"title": "Launch the beta"}, ctx)
    run_tool("update_goal_status", {"title": "Launch the beta", "status": "achieved"}, ctx)
    run_tool("save_goal", {"title": "Ship voice notes"}, ctx)

    active = run_tool("list_goals", {}, ctx)
    assert "Ship voice notes" in active
    assert "Launch the beta" not in active

    everything = run_tool("list_goals", {"status": "all"}, ctx)
    assert "Launch the beta" in everything
    assert "Ship voice notes" in everything


def test_list_goals_reports_none(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    assert run_tool("list_goals", {}, ctx) == "No active goals."
    assert run_tool("list_goals", {"status": "all"}, ctx) == "No goals."


def test_update_goal_status_pauses_a_goal(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    run_tool("save_goal", {"title": "Learn Spanish"}, ctx)

    result = run_tool("update_goal_status", {"title": "Learn Spanish", "status": "paused"}, ctx)

    assert "now paused" in result
    assert "Learn Spanish" not in run_tool("list_goals", {}, ctx)
    assert "Learn Spanish" in run_tool("list_goals", {"status": "paused"}, ctx)


def test_update_goal_status_rejects_an_unknown_goal(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("update_goal_status", {"title": "Nonexistent", "status": "achieved"}, ctx)

    assert "no goal found" in result.lower()


def test_update_goal_status_rejects_an_unknown_status(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    run_tool("save_goal", {"title": "Learn Spanish"}, ctx)

    result = run_tool("update_goal_status", {"title": "Learn Spanish", "status": "bogus"}, ctx)

    assert "unknown status" in result.lower()
