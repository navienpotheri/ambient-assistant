"""Google Sheets - create a spreadsheet, seeded with initial rows."""

from __future__ import annotations

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def _service(creds: Credentials):
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def create_spreadsheet(creds: Credentials, title: str, rows: list[list[str]]) -> str:
    """Create a spreadsheet with `title`, write `rows` starting at A1, return its URL."""
    svc = _service(creds)
    sheet = svc.spreadsheets().create(body={"properties": {"title": title}}).execute()
    spreadsheet_id = sheet["spreadsheetId"]
    if rows:
        svc.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range="A1",
            valueInputOption="RAW",
            body={"values": rows},
        ).execute()
    return sheet["spreadsheetUrl"]
