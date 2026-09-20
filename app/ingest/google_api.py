"""Thin wrappers over the Gmail and Calendar APIs, shaped for the sync logic.

The sync functions in google_sync.py depend only on these method signatures, so tests
substitute fakes.
"""

from __future__ import annotations

from datetime import datetime, timezone

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.config import settings


class HistoryTooOld(Exception):
    pass


class SyncTokenInvalid(Exception):
    pass


def _ms_to_dt(ms: str | int) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)


def _rfc3339(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class GmailApiReader:
    def __init__(self, creds: Credentials) -> None:
        self._svc = build("gmail", "v1", credentials=creds, cache_discovery=False)

    def current_history_id(self) -> str:
        return str(self._svc.users().getProfile(userId="me").execute()["historyId"])

    def email_address(self) -> str:
        return self._svc.users().getProfile(userId="me").execute()["emailAddress"]

    def list_message_ids_since(self, after_epoch_s: int) -> list[str]:
        ids: list[str] = []
        page = None
        while True:
            resp = (
                self._svc.users()
                .messages()
                .list(userId="me", q=f"after:{after_epoch_s}", pageToken=page, maxResults=200)
                .execute()
            )
            ids += [m["id"] for m in resp.get("messages", [])]
            page = resp.get("nextPageToken")
            if not page:
                return ids

    def history_since(self, start_history_id: str) -> tuple[list[str], str]:
        added: list[str] = []
        page = None
        latest = start_history_id
        try:
            while True:
                resp = (
                    self._svc.users()
                    .history()
                    .list(
                        userId="me",
                        startHistoryId=start_history_id,
                        historyTypes=["messageAdded"],
                        pageToken=page,
                    )
                    .execute()
                )
                latest = str(resp.get("historyId", latest))
                for h in resp.get("history", []):
                    added += [m["message"]["id"] for m in h.get("messagesAdded", [])]
                page = resp.get("nextPageToken")
                if not page:
                    return list(dict.fromkeys(added)), latest
        except HttpError as exc:
            if exc.resp.status == 404:
                raise HistoryTooOld from exc
            raise

    def get_message(self, mid: str) -> dict:
        msg = (
            self._svc.users()
            .messages()
            .get(
                userId="me",
                id=mid,
                format="metadata",
                metadataHeaders=["From", "To", "Subject", "Date"],
            )
            .execute()
        )
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        labels = msg.get("labelIds", [])
        return {
            "id": msg["id"],
            "thread_id": msg.get("threadId", ""),
            "from": headers.get("From", ""),
            "to": headers.get("To", ""),
            "subject": headers.get("Subject", "(no subject)"),
            "snippet": msg.get("snippet", ""),
            "date": _ms_to_dt(msg.get("internalDate", "0")),
            "is_from_owner": "SENT" in labels,
            "labels": labels,
        }

    def start_watch(self, topic: str) -> dict:
        return (
            self._svc.users()
            .watch(userId="me", body={"topicName": topic, "labelIds": ["INBOX", "SENT"]})
            .execute()
        )

    def stop_watch(self) -> None:
        self._svc.users().stop(userId="me").execute()


class CalendarApiReader:
    def __init__(self, creds: Credentials) -> None:
        self._svc = build("calendar", "v3", credentials=creds, cache_discovery=False)

    def list_events(
        self, sync_token: str | None = None, time_min: datetime | None = None
    ) -> tuple[list[dict], str | None]:
        items: list[dict] = []
        page = None
        next_token = None
        try:
            while True:
                params = {
                    "calendarId": "primary",
                    "singleEvents": True,
                    "showDeleted": True,
                    "pageToken": page,
                    "maxResults": 250,
                }
                if sync_token:
                    params["syncToken"] = sync_token
                elif time_min:
                    params["timeMin"] = _rfc3339(time_min)
                resp = self._svc.events().list(**params).execute()
                items += [self._norm(e) for e in resp.get("items", [])]
                next_token = resp.get("nextSyncToken", next_token)
                page = resp.get("nextPageToken")
                if not page:
                    return items, next_token
        except HttpError as exc:
            if exc.resp.status == 410:
                raise SyncTokenInvalid from exc
            raise

    @staticmethod
    def _norm(e: dict) -> dict:
        start = e.get("start", {})
        end = e.get("end", {})
        organizer = e.get("organizer", {})
        return {
            "id": e["id"],
            "status": e.get("status", "confirmed"),
            "summary": e.get("summary", "(no title)"),
            "description": e.get("description", ""),
            "location": e.get("location"),
            "organizer": organizer.get("email", ""),
            "self_organized": bool(organizer.get("self")),
            "start": start.get("dateTime") or start.get("date"),
            "end": end.get("dateTime") or end.get("date"),
            "attendees": [a["email"] for a in e.get("attendees", []) if a.get("email")],
            "link": e.get("htmlLink"),
        }

    def create_event(
        self,
        summary: str,
        start_iso: str,
        end_iso: str,
        location: str | None = None,
        attendees: list[str] | None = None,
    ) -> dict:
        body: dict = {
            "summary": summary,
            "start": {"dateTime": start_iso, "timeZone": settings.user_timezone},
            "end": {"dateTime": end_iso, "timeZone": settings.user_timezone},
        }
        if location:
            body["location"] = location
        if attendees:
            body["attendees"] = [{"email": a} for a in attendees]
        return (
            self._svc.events()
            .insert(calendarId="primary", body=body, sendUpdates="all" if attendees else "none")
            .execute()
        )

    def update_event(
        self,
        event_id: str,
        *,
        title: str | None = None,
        start_iso: str | None = None,
        end_iso: str | None = None,
        location: str | None = None,
        attendees: list[str] | None = None,
    ) -> dict:
        body: dict = {}
        if title:
            body["summary"] = title
        if start_iso:
            body["start"] = {"dateTime": start_iso, "timeZone": settings.user_timezone}
        if end_iso:
            body["end"] = {"dateTime": end_iso, "timeZone": settings.user_timezone}
        if location:
            body["location"] = location
        if attendees:
            body["attendees"] = [{"email": a} for a in attendees]
        return (
            self._svc.events()
            .patch(
                calendarId="primary",
                eventId=event_id,
                body=body,
                sendUpdates="all" if attendees else "none",
            )
            .execute()
        )

    def delete_event(self, event_id: str) -> None:
        self._svc.events().delete(calendarId="primary", eventId=event_id).execute()

    def start_watch(self, callback_url: str, channel_id: str, token: str) -> dict:
        return (
            self._svc.events()
            .watch(
                calendarId="primary",
                body={
                    "id": channel_id,
                    "type": "web_hook",
                    "address": callback_url,
                    "token": token,
                    "params": {"ttl": "604800"},
                },
            )
            .execute()
        )

    def stop_channel(self, channel_id: str, resource_id: str) -> None:
        self._svc.channels().stop(body={"id": channel_id, "resourceId": resource_id}).execute()
