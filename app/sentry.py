from __future__ import annotations

import sentry_sdk

from app.config import settings


def init_sentry() -> None:
    """Wire up Sentry if a DSN is configured; a no-op otherwise.

    Shared by the web app and the cron scripts (run_sweep, sync_google) - errors in a
    cron job only ever showed up in Railway logs before, easy to miss since nothing
    pages anyone. Once called, every existing log.exception() call and unhandled
    exception is captured automatically, no other code changes needed.
    """
    if settings.sentry_dsn:
        sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.app_env)
