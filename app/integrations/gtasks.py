"""Google Tasks - thin wrapper, shaped like the other integrations in this package."""

from __future__ import annotations

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def _service(creds: Credentials):
    return build("tasks", "v1", credentials=creds, cache_discovery=False)


def list_tasks(creds: Credentials, max_results: int = 20) -> list[dict]:
    svc = _service(creds)
    resp = (
        svc.tasks()
        .list(tasklist="@default", showCompleted=False, maxResults=max(1, min(max_results, 100)))
        .execute()
    )
    return [
        {"id": t["id"], "title": t.get("title", "(untitled)"), "due": t.get("due")}
        for t in resp.get("items", [])
    ]


def create_task(creds: Credentials, title: str, notes: str | None = None, due: str | None = None) -> str:
    svc = _service(creds)
    body: dict = {"title": title}
    if notes:
        body["notes"] = notes
    if due:
        body["due"] = due
    task = svc.tasks().insert(tasklist="@default", body=body).execute()
    return str(task["id"])
