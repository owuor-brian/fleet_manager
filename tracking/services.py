"""Owner-only location features: geofence edits, breach acknowledgement, live view."""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.permissions import require_owner
from core.audit import audited_as_user
from core.models import AppSettings
from rentals.models import Hire, Vehicle, VehicleStatus
from rentals.services import BusinessRuleError, summarise_hire, with_totals
from tracking.geometry import BoundaryError, extract_boundary
from tracking.models import Breach, Geofence, Position, VehicleGeoState


@audited_as_user
def set_geofence(user, name: str, geojson) -> Geofence:
    """Save a new boundary version and make it the active one (FR-F1)."""
    require_owner(user)
    try:
        boundary = extract_boundary(geojson)
    except BoundaryError as exc:
        raise BusinessRuleError(str(exc)) from exc
    with transaction.atomic():
        for old in Geofence.objects.select_for_update().filter(active=True):
            old.active = False
            old.save()
        return Geofence.objects.create(
            name=(name or "").strip() or "Nairobi", geojson=boundary, active=True, created_by=user
        )


@audited_as_user
def acknowledge_breach(user, breach: Breach, note: str = "") -> Breach:
    """Owner acknowledges (FR-F7). The badge clears once also back inside."""
    require_owner(user)
    with transaction.atomic():
        b = Breach.objects.select_for_update().get(pk=breach.pk)
        if b.acknowledged_at:
            raise BusinessRuleError("Breach already acknowledged.")
        b.acknowledged_at = timezone.now()
        b.acknowledged_by = user
        b.ack_note = (note or "").strip()
        b.save()
    return b


def badge_breaches():
    """Breaches that still show a red badge: open, or not yet acknowledged."""
    return Breach.objects.filter(Q(closed_at__isnull=True) | Q(acknowledged_at__isnull=True))


def alert_count() -> int:
    return badge_breaches().values("vehicle").distinct().count()


def live_vehicles(now=None) -> list[dict]:
    """The owner's live view (FR-G5, FR-F6, FR-G4): one row per non-archived vehicle."""
    now = now or timezone.now()
    cfg = AppSettings.load()
    stale_before = now - timedelta(minutes=cfg.stale_after_minutes)
    vehicles = list(Vehicle.objects.exclude(status=VehicleStatus.ARCHIVED).order_by("plate"))
    states = {s.vehicle_id: s for s in VehicleGeoState.objects.filter(vehicle__in=vehicles)}
    alerts: dict = {}
    for b in badge_breaches().filter(vehicle__in=vehicles).order_by("vehicle_id", "-opened_at"):
        alerts.setdefault(b.vehicle_id, b)
    open_hires = {
        h.vehicle_id: h
        for h in with_totals(Hire.objects.open().filter(vehicle__in=vehicles).select_related("client"))
    }
    grace = cfg.return_grace_minutes
    rows = []
    for v in vehicles:
        s = states.get(v.id)
        b = alerts.get(v.id)
        h = open_hires.get(v.id)
        summary = summarise_hire(h, now=now, grace=grace) if h else None
        recorded = s.recorded_at if s else None
        rows.append(
            {
                "vehicle_id": str(v.id),
                "plate": v.plate,
                "make": v.make,
                "model": v.model,
                "status": v.status,
                "gps_provider": v.gps_provider,
                "gps_device_id": v.gps_device_id,
                "lat": s.lat if s else None,
                "lon": s.lon if s else None,
                "recorded_at": recorded.isoformat() if recorded else None,
                "recorded_label": timezone.localtime(recorded).strftime("%d %b %Y, %H:%M") if recorded else None,
                "speed_kph": float(s.speed_kph) if s and s.speed_kph is not None else None,
                "ignition": s.ignition if s else None,
                "geo_state": s.geo_state if s else "unknown",
                "is_stale": recorded is None or recorded < stale_before,
                "alert_breach_id": str(b.id) if b else None,
                "alert_closed": bool(b and b.closed_at),
                "client_name": h.client.full_name if h else None,
                "client_phone": h.client.phone if h else None,
                "hire_state": summary.state_label if summary else None,
            }
        )
    rows.sort(key=lambda r: (r["alert_breach_id"] is None, r["plate"]))
    return rows


def purge_old_positions(now=None) -> int:
    """Delete location history older than the retention period (NFR-6)."""
    days = AppSettings.load().location_retention_days
    cutoff = (now or timezone.now()) - timedelta(days=days)
    deleted, _ = Position.objects.filter(recorded_at__lt=cutoff).delete()
    return deleted
