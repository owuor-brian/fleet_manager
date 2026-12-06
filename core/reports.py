"""Owner reports: revenue, utilisation and breaches per vehicle for a period."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q, Sum
from django.utils import timezone

from rentals.models import Hire, Payment, Vehicle
from tracking.models import Breach


@dataclass
class VehicleRow:
    vehicle: Vehicle
    revenue_minor: int = 0
    hires_started: int = 0
    days_charged: int = 0
    hours_on_hire: float = 0.0
    utilisation_pct: float = 0.0
    breaches: int = 0


@dataclass
class Report:
    start: datetime
    end: datetime
    rows: list[VehicleRow] = field(default_factory=list)

    @property
    def total_revenue_minor(self) -> int:
        return sum(r.revenue_minor for r in self.rows)

    @property
    def total_hires(self) -> int:
        return sum(r.hires_started for r in self.rows)

    @property
    def total_days(self) -> int:
        return sum(r.days_charged for r in self.rows)

    @property
    def total_breaches(self) -> int:
        return sum(r.breaches for r in self.rows)

    @property
    def average_utilisation_pct(self) -> float:
        return round(sum(r.utilisation_pct for r in self.rows) / len(self.rows), 1) if self.rows else 0.0


def period_bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(date_from, time.min), tz)
    end = timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), tz)
    return start, end


def build_report(date_from: date, date_to: date, now: datetime | None = None) -> Report:
    now = now or timezone.now()
    start, end = period_bounds(date_from, date_to)
    period_hours = max((min(end, now) - start).total_seconds() / 3600, 0)
    report = Report(start=start, end=end)

    revenue = dict(
        Payment.objects.filter(received_at__gte=start, received_at__lt=end)
        .values_list("hire__vehicle_id")
        .annotate(total=Sum("amount_minor"))
    )
    started = dict(
        Hire.objects.filter(start_at__gte=start, start_at__lt=end, cancelled_at__isnull=True)
        .values_list("vehicle_id")
        .annotate(n=Count("id"))
    )
    days = dict(
        Hire.objects.filter(returned_at__gte=start, returned_at__lt=end)
        .values_list("vehicle_id")
        .annotate(d=Sum("days_charged"))
    )
    breaches = dict(
        Breach.objects.filter(opened_at__gte=start, opened_at__lt=end).values_list("vehicle_id").annotate(n=Count("id"))
    )
    overlap: dict = {}
    hires = Hire.objects.filter(cancelled_at__isnull=True, start_at__lt=end).filter(
        Q(returned_at__isnull=True) | Q(returned_at__gt=start)
    )
    for h in hires.only("vehicle_id", "start_at", "returned_at"):
        a = max(h.start_at, start)
        b = min(h.returned_at or now, end, now)
        if b > a:
            overlap[h.vehicle_id] = overlap.get(h.vehicle_id, 0.0) + (b - a).total_seconds() / 3600

    for v in Vehicle.objects.order_by("plate"):
        hours = overlap.get(v.id, 0.0)
        row = VehicleRow(
            vehicle=v,
            revenue_minor=int(revenue.get(v.id) or 0),
            hires_started=int(started.get(v.id) or 0),
            days_charged=int(days.get(v.id) or 0),
            hours_on_hire=round(hours, 1),
            utilisation_pct=round(100 * hours / period_hours, 1) if period_hours else 0.0,
            breaches=int(breaches.get(v.id) or 0),
        )
        if v.status != "archived" or any([row.revenue_minor, row.hires_started, row.days_charged, row.breaches]):
            report.rows.append(row)
    return report
