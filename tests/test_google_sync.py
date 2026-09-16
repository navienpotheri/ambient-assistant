from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.ingest.google_sync import sync_account
from app.models import OAuthAccount, TimelineItem

NOW = datetime(2026, 9, 20, 12, 0, tzinfo=timezone.utc)


def _msg(mid, frm, to, subject, snippet, sent=False):
    return {
        "id": mid,
        "thread_id": f"th-{mid}",
        "from": frm,
        "to": to,
        "subject": subject,
        "snippet": snippet,
        "date": NOW,
        "is_from_owner": sent,
    }


class FakeGmail:
    def __init__(self):
        self.msgs: dict[str, dict] = {}
        self.backfill_ids: list[str] = []
        self.history: dict[str, tuple[list[str], str]] = {}
        self.hid = "100"

    def current_history_id(self):
        return self.hid

    def email_address(self):
        return "me@example.com"

    def list_message_ids_since(self, after_epoch_s):
        return list(self.backfill_ids)

    def history_since(self, start):
        return self.history.get(start, ([], start))

    def get_message(self, mid):
        return self.msgs[mid]

    def start_watch(self, topic):
        return {"expiration": "99999999999000", "historyId": self.hid}


class FakeCalendar:
    def __init__(self, batches):
        self._batches = batches
        self._i = 0

    def list_events(self, sync_token=None, time_min=None):
        batch = self._batches[min(self._i, len(self._batches) - 1)]
        self._i += 1
        return batch

    def start_watch(self, cb, cid, tok):
        return {"resourceId": "res-1", "expiration": "99999999999000"}

    def stop_channel(self, cid, rid):
        pass


def _event(eid, summary, start, status="confirmed"):
    return {
        "id": eid,
        "status": status,
        "summary": summary,
        "description": "",
        "location": None,
        "organizer": "me@example.com",
        "self_organized": True,
        "start": start,
        "end": start,
    }


def _account(db, user):
    acct = OAuthAccount(
        user_id=user.id, provider="google", account_email="me@example.com",
        access_token="a", refresh_token="r",
    )
    db.add(acct)
    db.commit()
    return acct


def test_ingest_message_skips_a_404_without_raising(db, user):
    from types import SimpleNamespace

    from googleapiclient.errors import HttpError

    from app.ingest.google_sync import _ingest_message

    class Reader:
        def get_message(self, mid):
            raise HttpError(SimpleNamespace(status=404, reason="Not Found"), b"not found")

    ok = _ingest_message(db, user.id, Reader(), "gone", "me@example.com")

    assert ok is False
    assert db.query(TimelineItem).count() == 0


def test_ingest_message_reraises_non_404_errors(db, user):
    from types import SimpleNamespace

    from googleapiclient.errors import HttpError

    from app.ingest.google_sync import _ingest_message

    class Reader:
        def get_message(self, mid):
            raise HttpError(SimpleNamespace(status=500, reason="Server Error"), b"server error")

    with pytest.raises(HttpError):
        _ingest_message(db, user.id, Reader(), "x", "me@example.com")


def test_gmail_backfill_then_incremental(db, user):
    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1", "m2"]
    g.msgs = {
        "m1": _msg("m1", "Sam <sam@x.co>", "me@example.com", "Hi", "hello there"),
        "m2": _msg("m2", "me@example.com", "Sam <sam@x.co>", "Re: Hi", "replying", sent=True),
    }
    cal = FakeCalendar([([], "tok-1")])

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    emails = db.query(TimelineItem).filter(TimelineItem.kind == "email").all()
    assert {e.external_id for e in emails} == {"m1", "m2"}
    assert acct.sync_state.gmail_history_id == "100"
    assert next(e for e in emails if e.external_id == "m2").is_from_owner is True

    # incremental: one new message since historyId 100
    g.history["100"] = (["m3"], "140")
    g.msgs["m3"] = _msg("m3", "Priya <p@y.co>", "me@example.com", "SOW", "need the sow")
    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    assert db.query(TimelineItem).filter(TimelineItem.kind == "email").count() == 3
    assert acct.sync_state.gmail_history_id == "140"


def test_gmail_backfill_treats_self_sent_mail_as_from_owner_even_without_sent_label(db, user):
    """Real production case: a message unmistakably from the owner's own address (From
    header matches the connected account) came back from Gmail's API without the SENT
    label - a known quirk when mail is sent through a third-party client over IMAP rather
    than through Gmail itself. Without the address cross-check, this reaches detectors
    backwards (e.g. awaiting_reply treating the owner's own outbound note as someone else
    waiting on a reply)."""
    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1"]
    self_sent = _msg(
        "m1", "Navien Potheri Raamesh <me@example.com>", "someone@x.co",
        "Re: RSVP followup", "Apologies for the delay - I'd still love to attend",
        sent=False,  # Gmail didn't apply the SENT label, despite the From address
    )
    self_sent["labels"] = ["INBOX"]
    g.msgs = {"m1": self_sent}
    cal = FakeCalendar([([], "tok-1")])

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    item = db.query(TimelineItem).filter(TimelineItem.external_id == "m1").one()
    assert item.is_from_owner is True


def test_gmail_backfill_skips_bulk_labeled_mail(db, user):
    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1", "m2"]
    newsletter = _msg("m1", "Medium Daily Digest <noreply@medium.com>", "me@example.com",
                       "Today's stories", "Become a member")
    newsletter["labels"] = ["INBOX", "CATEGORY_PROMOTIONS"]
    personal = _msg("m2", "Sam <sam@x.co>", "me@example.com", "Hi", "hello there")
    personal["labels"] = ["INBOX", "CATEGORY_PERSONAL"]
    g.msgs = {"m1": newsletter, "m2": personal}
    cal = FakeCalendar([([], "tok-1")])

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    emails = db.query(TimelineItem).filter(TimelineItem.kind == "email").all()
    assert {e.external_id for e in emails} == {"m2"}


def test_gmail_backfill_skips_newsletter_mislabeled_as_personal(db, user):
    """Gmail's own CATEGORY_* labels aren't consistent for the same sender - a real
    production case had the identical newsletter land under CATEGORY_UPDATES once and
    CATEGORY_PERSONAL another time. Without a sender-pattern backstop, the mislabeled
    copy reaches detectors that assume a real person wrote it (e.g. awaiting_reply)."""
    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1"]
    newsletter = _msg(
        "m1", "ETTelecom Latest News <newsletter@ettelecom.com>", "me@example.com",
        "Telcos face 'opex trap'?", "Vodafone Idea seeks loan for capex",
    )
    newsletter["labels"] = ["INBOX", "CATEGORY_PERSONAL"]  # Gmail's classifier misfired
    g.msgs = {"m1": newsletter}
    cal = FakeCalendar([([], "tok-1")])

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    assert db.query(TimelineItem).count() == 0


def test_gmail_backfill_tags_commerce_receipts_even_if_labeled_bulk(db, user):
    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1", "m2"]
    receipt = _msg("m1", "Zomato <noreply@zomato.com>", "me@example.com",
                    "Your order is confirmed", "Arriving in 30 min")
    receipt["labels"] = ["INBOX", "CATEGORY_UPDATES"]  # would be filtered as bulk otherwise
    newsletter = _msg("m2", "Medium <noreply@medium.com>", "me@example.com",
                       "Today's stories", "Become a member")
    newsletter["labels"] = ["INBOX", "CATEGORY_PROMOTIONS"]
    g.msgs = {"m1": receipt, "m2": newsletter}
    cal = FakeCalendar([([], "tok-1")])

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    items = db.query(TimelineItem).all()
    assert {i.external_id for i in items} == {"m1"}
    assert items[0].kind == "receipt"
    assert items[0].data.get("vendor") == "zomato"


def test_gmail_backfill_excludes_vendor_marketing_mail_from_receipts(db, user):
    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1", "m2"]
    order = _msg("m1", "Amazon <auto-confirm@amazon.in>", "me@example.com",
                  "Your order has been shipped", "Arriving Tuesday")
    order["labels"] = ["INBOX"]
    marketing = _msg("m2", "Amazon <auto-confirm@amazon.in>", "me@example.com",
                      "We found something you might like", "Check out these picks")
    marketing["labels"] = ["INBOX"]
    g.msgs = {"m1": order, "m2": marketing}
    cal = FakeCalendar([([], "tok-1")])

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    receipts = db.query(TimelineItem).filter(TimelineItem.kind == "receipt").all()
    assert {r.external_id for r in receipts} == {"m1"}


def test_gmail_backfill_switches_to_incremental_after_hitting_rate_limit(db, user):
    import json as jsonlib
    from types import SimpleNamespace

    from googleapiclient.errors import HttpError

    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1", "m2", "m3"]
    g.msgs = {"m1": _msg("m1", "Sam <sam@x.co>", "me@example.com", "Hi", "hello there")}

    quota_body = jsonlib.dumps({
        "error": {
            "message": "Quota exceeded for quota metric 'Total Query Cost'",
            "errors": [{"message": "Quota exceeded", "domain": "usageLimits",
                        "reason": "rateLimitExceeded"}],
        }
    }).encode()

    real_get_message = g.get_message
    calls = {"n": 0}

    def flaky_get_message(mid):
        calls["n"] += 1
        if calls["n"] == 2:
            raise HttpError(SimpleNamespace(status=403, reason="Forbidden"), quota_body)
        return real_get_message(mid)

    g.get_message = flaky_get_message
    cal = FakeCalendar([([], "tok-1")])

    result = sync_account(db, user.id, acct, gmail=g, calendar=cal)

    # didn't crash, and calendar still got a chance to run despite gmail hitting a quota
    assert result["calendar"] == 0
    assert acct.sync_state.gmail_history_id == "100"  # set so the next sweep goes incremental
    assert db.query(TimelineItem).filter(TimelineItem.kind == "email").count() == 1


def test_gmail_backfill_commits_progress_even_if_the_followup_historyid_call_is_also_limited(
    db, user
):
    """Regression test: the follow-up current_history_id() call used to run unguarded right
    after a rate-limited backfill. If Gmail's quota was still exhausted, that call raised too -
    and since upsert_item never commits on its own, every message ingested that round was
    silently rolled back along with it."""
    import json as jsonlib
    from types import SimpleNamespace

    from googleapiclient.errors import HttpError

    acct = _account(db, user)
    g = FakeGmail()
    g.backfill_ids = ["m1", "m2"]
    g.msgs = {
        "m1": _msg("m1", "Sam <sam@x.co>", "me@example.com", "Hi", "hello there"),
        "m2": _msg("m2", "Priya <p@y.co>", "me@example.com", "SOW", "need the sow"),
    }

    quota_body = jsonlib.dumps({
        "error": {
            "message": "Quota exceeded for quota metric 'Total Query Cost'",
            "errors": [{"message": "Quota exceeded", "domain": "usageLimits",
                        "reason": "rateLimitExceeded"}],
        }
    }).encode()

    def flaky_get_message(mid):
        if mid == "m2":
            raise HttpError(SimpleNamespace(status=403, reason="Forbidden"), quota_body)
        return {
            "m1": g.msgs["m1"],
        }[mid]

    def flaky_current_history_id():
        raise HttpError(SimpleNamespace(status=403, reason="Forbidden"), quota_body)

    g.get_message = flaky_get_message
    g.current_history_id = flaky_current_history_id
    cal = FakeCalendar([([], "tok-1")])

    result = sync_account(db, user.id, acct, gmail=g, calendar=cal)

    assert result["gmail"] == 1  # ingested m1 before hitting the limit on m2
    assert acct.sync_state.gmail_history_id is None  # will retry backfill next sweep
    # the message ingested before hitting the limit must still have been committed
    assert db.query(TimelineItem).filter(TimelineItem.kind == "email").count() == 1
    assert result["calendar"] == 0  # calendar still ran despite gmail failing entirely


def test_calendar_sync_and_cancellation(db, user):
    acct = _account(db, user)
    g = FakeGmail()
    g.msgs = {}
    cal = FakeCalendar([
        ([_event("e1", "Standup", "2026-09-21T09:00:00+00:00"),
          _event("e2", "1:1", "2026-09-22T15:00:00+00:00")], "ctok-1"),
        ([_event("e1", "Standup", "2026-09-21T09:00:00+00:00", status="cancelled")], "ctok-2"),
    ])

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    assert db.query(TimelineItem).filter(TimelineItem.kind == "event").count() == 2
    assert acct.sync_state.calendar_sync_token == "ctok-1"

    sync_account(db, user.id, acct, gmail=g, calendar=cal)
    remaining = db.query(TimelineItem).filter(TimelineItem.kind == "event").all()
    assert {e.external_id for e in remaining} == {"e2"}
    assert acct.sync_state.calendar_sync_token == "ctok-2"
