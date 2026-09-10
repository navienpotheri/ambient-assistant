from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.context.base import CalEvent, ContextNotConnected, EmailHit
from app.integrations import gcal, gmail
from app.integrations.google_oauth import GoogleNotConnected, get_google_credentials
from app.models import Draft


class GoogleContextProvider:
    def __init__(self, db: Session, user_id: int) -> None:
        self.db = db
        self.user_id = user_id

    def _creds(self):
        try:
            return get_google_credentials(self.db, self.user_id)
        except GoogleNotConnected as exc:
            raise ContextNotConnected(
                "The user's Google account is not connected. Ask them to open "
                f"{settings.public_base_url}/oauth/google/start in a browser, then text again."
            ) from exc

    def search_email(self, query: str, max_results: int) -> list[EmailHit]:
        return gmail.search(self._creds(), query, max_results)

    def upcoming_events(self, days_ahead: int) -> list[CalEvent]:
        return gcal.upcoming(self._creds(), days_ahead)

    def create_draft(self, to: str, subject: str, body: str) -> str:
        draft_id = gmail.create_draft(self._creds(), to, subject, body)
        self.db.add(
            Draft(
                user_id=self.user_id,
                to_addr=to,
                subject=subject,
                body=body,
                external_id=draft_id,
            )
        )
        self.db.commit()
        return (
            f"Drafted an email to {to} ('{subject}'). It is waiting in the user's Gmail "
            "drafts - not sent."
        )

    def add_event(
        self, title: str, start_iso: str, end_iso: str, location: str | None = None
    ) -> str:
        # Calendar scope is read-only in Phase 0.
        return (
            "I could not add it to the user's Google Calendar automatically - calendar "
            "write lands in Phase 1. Tell the user to add it manually for now."
        )
