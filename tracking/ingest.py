"""Store one position and run the geofence rules (FR-G3, FR-F2 to FR-F7).

Returns what happened, as the previous ingest_position() SQL function did:
invalid_position, invalid_time, unknown_device, duplicate, history_only,
stored_no_geofence, inside, breach_closed, outside_pending, outside,
breach_opened.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.audit import acting_as
from core.models import AppSettings
from rentals.models import Hire, Vehicle
from tracking.geometry import covers
from tracking.models import Breach, Geofence, GeoState, Position, VehicleGeoState

PROVIDERS = ("protrack", "gpsgo")


@dataclass(frozen=True)
class PositionRecord:
    """The standard shape every tracker adapter produces (FR-G0)."""

    provider: str
    device_id: str
    lat: float
    lon: float
    recorded_at: datetime
    speed_kph: float | None = None
    course: int | None = None
    ignition: bool | None = None


def _speed(value) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(round(float(value), 1)))


def ingest_position(p: PositionRecord, now: datetime | None = None) -> str:
    now = now or timezone.now()
    if (
        p.lat is None
        or p.lon is None
        or not (-90 <= p.lat <= 90)
        or not (-180 <= p.lon <= 180)
        or (p.lat == 0 and p.lon == 0)
    ):
        return "invalid_position"
    if p.recorded_at is None or timezone.is_naive(p.recorded_at) or p.recorded_at > now + timedelta(minutes=10):
        return "invalid_time"

    # GPS-driven changes are system actions in the audit log (FR-A3).
    with acting_as(None), transaction.atomic():
        vehicle = Vehicle.objects.filter(gps_provider=p.provider, gps_device_id=p.device_id).first()
        if vehicle is None:
            return "unknown_device"

        if Position.objects.filter(device_id=p.device_id, recorded_at=p.recorded_at).exists():
            return "duplicate"
        try:
            with transaction.atomic():
                Position.objects.create(
                    vehicle=vehicle,
                    device_id=p.device_id,
                    recorded_at=p.recorded_at,
                    lat=p.lat,
                    lon=p.lon,
                    speed_kph=_speed(p.speed_kph),
                    course=p.course,
                    ignition=p.ignition,
                )
        except IntegrityError:
            return "duplicate"

        VehicleGeoState.objects.get_or_create(vehicle=vehicle)
        state = VehicleGeoState.objects.select_for_update().get(vehicle=vehicle)

        # Older than the live point: kept as history, but it does not move the
        # marker and is not checked against the geofence out of order.
        if state.recorded_at is not None and p.recorded_at <= state.recorded_at:
            return "history_only"

        state.lat, state.lon, state.recorded_at = p.lat, p.lon, p.recorded_at
        state.speed_kph, state.course, state.ignition = _speed(p.speed_kph), p.course, p.ignition

        fence = Geofence.objects.filter(active=True).first()
        if fence is None:
            state.save()
            return "stored_no_geofence"

        if covers(fence.geojson, p.lat, p.lon):
            state.geo_state = GeoState.INSIDE
            state.outside_since = None
            state.outside_points = 0
            state.save()
            closed = False
            for breach in Breach.objects.select_for_update().filter(vehicle=vehicle, closed_at__isnull=True):
                breach.closed_at = p.recorded_at
                breach.save()
                closed = True
            return "breach_closed" if closed else "inside"

        state.geo_state = GeoState.OUTSIDE
        state.outside_since = state.outside_since or p.recorded_at
        state.outside_points += 1
        state.save()

        if Breach.objects.filter(vehicle=vehicle, closed_at__isnull=True).exists():
            return "outside"

        cfg = AppSettings.load()
        if state.outside_points < cfg.breach_min_points or (p.recorded_at - state.outside_since) < timedelta(
            seconds=cfg.breach_min_seconds
        ):
            return "outside_pending"

        hire = Hire.objects.open().filter(vehicle=vehicle).first()
        try:
            with transaction.atomic():
                breach = Breach.objects.create(
                    vehicle=vehicle,
                    hire=hire,
                    geofence=fence,
                    opened_at=p.recorded_at,
                    exit_lat=p.lat,
                    exit_lon=p.lon,
                )
        except IntegrityError:
            return "outside"
        from notifications.queue import queue_breach_notifications

        queue_breach_notifications(breach)
        return "breach_opened"


def ingest_many(records: list[PositionRecord], send_now: bool = True) -> dict[str, int]:
    """Oldest first, so the live marker and geofence see points in order."""
    outcomes: dict[str, int] = {}
    for rec in sorted(records, key=lambda r: r.recorded_at):
        result = ingest_position(rec)
        outcomes[result] = outcomes.get(result, 0) + 1
    if send_now and outcomes.get("breach_opened"):
        from notifications.queue import process_notifications

        process_notifications()
    return outcomes
