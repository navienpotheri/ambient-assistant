from __future__ import annotations

from app.agent.loop import _owner_contacts
from app.agent.tools import ToolContext, run_tool


def test_save_contact_persists_a_new_contact(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("save_contact", {"name": "Mithra", "email": "mithra@example.com"}, ctx)

    assert "Mithra" in result
    assert "mithra@example.com" in _owner_contacts(db, user.id)


def test_save_contact_updates_the_same_person_instead_of_duplicating(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    run_tool("save_contact", {"name": "Mithra", "email": "old@example.com"}, ctx)
    run_tool("save_contact", {"name": "mithra", "phone": "+919876543210"}, ctx)

    contacts = _owner_contacts(db, user.id)
    assert contacts.count("Mithra") == 1
    assert "old@example.com" in contacts
    assert "+919876543210" in contacts


def test_save_contact_rejects_an_empty_name(db, user):
    ctx = ToolContext(db=db, user_id=user.id)
    result = run_tool("save_contact", {"name": "  ", "email": "x@example.com"}, ctx)

    assert "no name" in result.lower()
    assert _owner_contacts(db, user.id) == "No saved contacts yet."


def test_owner_contacts_prompt_context_reflects_saved_contacts(db, user):
    assert _owner_contacts(db, user.id) == "No saved contacts yet."

    ctx = ToolContext(db=db, user_id=user.id)
    run_tool("save_contact", {"name": "Mithra", "email": "mithra@example.com"}, ctx)

    assert "Mithra" in _owner_contacts(db, user.id)
