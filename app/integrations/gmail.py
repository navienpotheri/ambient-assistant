from __future__ import annotations

import base64
from email.mime.text import MIMEText

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.context.base import EmailHit


def _service(creds: Credentials):
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def search(creds: Credentials, query: str, max_results: int = 5) -> list[EmailHit]:
    svc = _service(creds)
    max_results = max(1, min(max_results, 15))
    resp = (
        svc.users()
        .messages()
        .list(userId="me", q=query, maxResults=max_results)
        .execute()
    )
    hits: list[EmailHit] = []
    for meta in resp.get("messages", []):
        msg = (
            svc.users()
            .messages()
            .get(
                userId="me",
                id=meta["id"],
                format="metadata",
                metadataHeaders=["From", "Subject", "Date"],
            )
            .execute()
        )
        headers = {
            h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])
        }
        hits.append(
            EmailHit(
                sender=headers.get("From", "?"),
                date=headers.get("Date", "?"),
                subject=headers.get("Subject", "(no subject)"),
                snippet=msg.get("snippet", "").strip(),
            )
        )
    return hits


def create_draft(creds: Credentials, to: str, subject: str, body: str) -> str:
    """Create a Gmail draft (never sends). Returns the draft id."""
    svc = _service(creds)
    mime = MIMEText(body)
    mime["To"] = to
    mime["Subject"] = subject
    raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()
    draft = (
        svc.users()
        .drafts()
        .create(userId="me", body={"message": {"raw": raw}})
        .execute()
    )
    return str(draft["id"])
