"""Scheduled jobs. Run by `manage.py run_worker`, the single-shot commands, or
POST /tasks/<name>/ with the X-Cron-Secret header."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def poll_gps() -> dict:
    """Poll Protrack for every Protrack vehicle and ingest the points (FR-G4)."""
    from tracking.adapters import protrack
    from tracking.ingest import ingest_many

    positions, note = protrack.poll()
    outcomes = ingest_many(positions) if positions else {}
    return {"received": len(positions), "outcomes": outcomes, "note": note}


def send_notifications() -> dict:
    from notifications.queue import process_notifications

    return process_notifications()


def purge_positions() -> dict:
    from tracking.services import purge_old_positions

    return {"deleted": purge_old_positions()}


TASKS = {
    "poll-gps": poll_gps,
    "send-notifications": send_notifications,
    "purge-positions": purge_positions,
}
