"""Google Docs - create a document with a body of plain text."""

from __future__ import annotations

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def _service(creds: Credentials):
    return build("docs", "v1", credentials=creds, cache_discovery=False)


def create_doc(creds: Credentials, title: str, content: str) -> str:
    """Create a doc titled `title` with `content` as its body, return its URL."""
    svc = _service(creds)
    doc = svc.documents().create(body={"title": title}).execute()
    doc_id = doc["documentId"]
    if content:
        svc.documents().batchUpdate(
            documentId=doc_id,
            body={"requests": [{"insertText": {"location": {"index": 1}, "text": content}}]},
        ).execute()
    return f"https://docs.google.com/document/d/{doc_id}/edit"
