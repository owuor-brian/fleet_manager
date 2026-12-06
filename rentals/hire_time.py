"""Rental time and money rules (FR-T1 to FR-T6, FR-P4, FR-P5).

This is the single, unit-tested implementation (FR-T7). The small countdown
script in static/js/app.js only re-labels the time left between page loads.

- Day n covers start + (n-1)*24h to start + n*24h. Midnight plays no part.
- paid_days = floor(total_paid / daily_rate); paid_until = start + paid_days*24h.
- Active while now < paid_until; Due back until paid_until + grace; then Overdue.
- Days charged at return = max(1, floor((return - start - grace) / 24h) + 1).
  The grace is subtracted once, at the final return only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

DAY = timedelta(hours=24)

STATE_LABEL = {
    "active": "Active",
    "due_back": "Due back",
    "overdue": "Overdue",
    "returned": "Returned",
    "cancelled": "Cancelled",
}


def paid_days(total_paid_minor: int, daily_rate_minor: int) -> int:
    if daily_rate_minor <= 0:
        raise ValueError("Daily rate must be positive")
    return max(int(total_paid_minor), 0) // int(daily_rate_minor)


def paid_until(start_at: datetime, days: int) -> datetime:
    return start_at + days * DAY


def days_charged_at(start_at: datetime, returned_at: datetime, grace_minutes: int) -> int:
    elapsed = returned_at - start_at - timedelta(minutes=grace_minutes)
    return max(1, (elapsed // DAY) + 1)


def hire_state(
    paid_until_at: datetime,
    grace_minutes: int,
    now: datetime,
    returned_at: datetime | None = None,
    cancelled_at: datetime | None = None,
) -> str:
    if cancelled_at:
        return "cancelled"
    if returned_at:
        return "returned"
    if now < paid_until_at:
        return "active"
    if now < paid_until_at + timedelta(minutes=grace_minutes):
        return "due_back"
    return "overdue"


@dataclass(frozen=True)
class HireTimeSummary:
    paid_days: int
    paid_until: datetime
    credit_minor: int
    state: str
    to_paid_until: timedelta  # positive while paid time remains
    grace_left: timedelta  # only while Due back
    days_charged_so_far: int
    balance_minor: int  # returned: + client owes, - credit due back; open: owed if returned now
    total_paid_minor: int
    daily_rate_minor: int
    grace_minutes: int

    @property
    def state_label(self) -> str:
        return STATE_LABEL[self.state]

    @property
    def is_open(self) -> bool:
        return self.state in {"active", "due_back", "overdue"}


def summarise(
    *,
    start_at: datetime,
    daily_rate_minor: int,
    total_paid_minor: int,
    grace_minutes: int,
    now: datetime,
    returned_at: datetime | None = None,
    days_charged: int | None = None,
    cancelled_at: datetime | None = None,
) -> HireTimeSummary:
    days = paid_days(total_paid_minor, daily_rate_minor)
    until = paid_until(start_at, days)
    state = hire_state(until, grace_minutes, now, returned_at, cancelled_at)
    if state == "cancelled":
        charged = 0
    elif days_charged is not None:
        charged = days_charged
    else:
        charged = days_charged_at(start_at, returned_at or now, grace_minutes)
    to_until = until - now
    grace_left = timedelta(minutes=grace_minutes) + to_until if state == "due_back" else timedelta(0)
    return HireTimeSummary(
        paid_days=days,
        paid_until=until,
        credit_minor=max(int(total_paid_minor), 0) - days * int(daily_rate_minor),
        state=state,
        to_paid_until=to_until,
        grace_left=grace_left,
        days_charged_so_far=charged,
        balance_minor=charged * int(daily_rate_minor) - int(total_paid_minor),
        total_paid_minor=int(total_paid_minor),
        daily_rate_minor=int(daily_rate_minor),
        grace_minutes=grace_minutes,
    )
