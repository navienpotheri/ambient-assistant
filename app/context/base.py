from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass
class EmailHit:
    sender: str
    date: str
    subject: str
    snippet: str


@dataclass
class CalEvent:
    id: int
    start: str
    end: str
    title: str
    location: str | None = None
    link: str | None = None
    attendees: list[str] = field(default_factory=list)


@dataclass
class OrderHit:
    vendor: str
    date: str
    subject: str
    snippet: str


@dataclass
class LocationView:
    lat: float
    lon: float
    place: str | None
    area: str | None
    updated_at: datetime
    source: str


class ContextNotConnected(Exception):
    """Raised when the backing data source (e.g. Google) is not connected."""

    def __init__(self, hint: str) -> None:
        self.hint = hint
        super().__init__(hint)


class ContextProvider(Protocol):
    def search_email(self, query: str, max_results: int) -> list[EmailHit]: ...

    def upcoming_events(self, days_ahead: int) -> list[CalEvent]: ...

    def recent_orders(self, max_results: int) -> list[OrderHit]: ...

    def create_draft(self, to: str, subject: str, body: str) -> str: ...

    def add_event(
        self,
        title: str,
        start_iso: str,
        end_iso: str,
        location: str | None = None,
        attendees: list[str] | None = None,
    ) -> str: ...

    def update_calendar_event(
        self,
        event_id: int,
        *,
        title: str | None = None,
        start_iso: str | None = None,
        end_iso: str | None = None,
        location: str | None = None,
        attendees: list[str] | None = None,
    ) -> str: ...

    def cancel_calendar_event(self, event_id: int) -> str: ...

    def list_tasks(self, max_results: int) -> str: ...

    def create_task(self, title: str, notes: str | None = None, due: str | None = None) -> str: ...

    def create_spreadsheet(self, title: str, rows: list[list[str]]) -> str: ...

    def create_doc(self, title: str, content: str) -> str: ...

    def create_presentation(self, title: str, slides: list[str]) -> str: ...

    def latest_location(self) -> LocationView | None: ...
