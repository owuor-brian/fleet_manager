"""The rental time rules (FR-T1 to FR-T6, FR-P4, FR-P5) as pure functions."""
from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from core.formatting import format_duration
from rentals.hire_time import days_charged_at, hire_state, paid_days, paid_until, summarise

RATE = 400_000
START = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)


def at(minutes: int) -> datetime:
    return START + timedelta(minutes=minutes)


class DaysChargedTests(SimpleTestCase):
    def test_boundaries_with_two_hour_grace(self):
        cases = [
            (1, 1), (23 * 60, 1), (25 * 60 + 59, 1),
            (26 * 60, 2),  # exactly 26 h: Overdue at that moment, so a 2nd day
            (26 * 60 + 1, 2), (49 * 60 + 59, 2), (50 * 60, 3), (50 * 60 + 1, 3),
        ]
        for minutes, days in cases:
            with self.subTest(minutes=minutes):
                self.assertEqual(days_charged_at(START, at(minutes), 120), days)

    def test_minimum_one_day(self):
        self.assertEqual(days_charged_at(START, START + timedelta(seconds=1), 120), 1)

    def test_grace_zero(self):
        self.assertEqual(days_charged_at(START, at(24 * 60), 0), 2)
        self.assertEqual(days_charged_at(START, at(24 * 60 - 1), 0), 1)


class PaidDaysTests(SimpleTestCase):
    def test_payments_never_buy_part_of_a_day(self):
        self.assertEqual(paid_days(600_000, RATE), 1)
        self.assertEqual(paid_days(799_999, RATE), 1)
        self.assertEqual(paid_days(800_000, RATE), 2)
        self.assertEqual(paid_days(0, RATE), 0)
        self.assertEqual(paid_days(-100, RATE), 0)

    def test_rate_must_be_positive(self):
        with self.assertRaises(ValueError):
            paid_days(100, 0)


class StateTests(SimpleTestCase):
    def test_states(self):
        until = paid_until(START, 1)
        self.assertEqual(until, START + 24 * H)
        self.assertEqual(hire_state(until, 120, START + 23 * H), "active")
        self.assertEqual(hire_state(until, 120, START + 24 * H), "due_back")
        self.assertEqual(hire_state(until, 120, START + 25 * H), "due_back")
        self.assertEqual(hire_state(until, 120, START + 26 * H), "overdue")
        self.assertEqual(hire_state(until, 120, START + 27 * H, returned_at=START + 26 * H), "returned")
        self.assertEqual(hire_state(until, 120, START + 27 * H, cancelled_at=START + H), "cancelled")

    def test_unpaid_hire_is_due_back_at_once(self):
        s = summarise(start_at=START, daily_rate_minor=RATE, total_paid_minor=0, grace_minutes=120, now=START + H)
        self.assertEqual(s.state, "due_back")

    def test_summary_numbers(self):
        s = summarise(start_at=START, daily_rate_minor=RATE, total_paid_minor=600_000, grace_minutes=120, now=START + 25 * H)
        self.assertEqual(s.paid_days, 1)
        self.assertEqual(s.credit_minor, 200_000)
        self.assertEqual(s.state, "due_back")
        self.assertEqual(s.grace_left, timedelta(hours=1))
        self.assertEqual(s.days_charged_so_far, 1)
        self.assertEqual(s.balance_minor, RATE - 600_000)

    def test_paying_while_due_back_extends_from_paid_until(self):
        s1 = summarise(start_at=START, daily_rate_minor=RATE, total_paid_minor=RATE, grace_minutes=120, now=START + 25 * H)
        s2 = summarise(start_at=START, daily_rate_minor=RATE, total_paid_minor=2 * RATE, grace_minutes=120, now=START + 25 * H)
        self.assertEqual(s2.paid_until - s1.paid_until, timedelta(hours=24))
        self.assertEqual(s2.state, "active")

    def test_returned_balance(self):
        owed = summarise(
            start_at=START, daily_rate_minor=RATE, total_paid_minor=RATE, grace_minutes=120,
            now=START + 40 * H, returned_at=START + 30 * H, days_charged=2,
        )
        self.assertEqual(owed.balance_minor, RATE)
        refund = summarise(
            start_at=START, daily_rate_minor=RATE, total_paid_minor=3 * RATE, grace_minutes=120,
            now=START + 40 * H, returned_at=START + 10 * H, days_charged=1,
        )
        self.assertEqual(refund.balance_minor, -2 * RATE)


class DurationFormatTests(SimpleTestCase):
    def test_format(self):
        self.assertEqual(format_duration(timedelta(days=2, hours=5, minutes=3)), "2 d 5 h")
        self.assertEqual(format_duration(timedelta(hours=5, minutes=20)), "5 h 20 m")
        self.assertEqual(format_duration(timedelta(minutes=12)), "12 m")
        self.assertEqual(format_duration(-timedelta(hours=1, minutes=5)), "−1 h 5 m")
