"""GPS positions, live state, the city geofence and breaches.

Location data is Owner-only (FR-G6): every view that reads these tables is
wrapped in owner_required.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from rentals.models import Hire, Vehicle


class Geofence(models.Model):
    """The city boundary (FR-F1). One active version; old versions are kept."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, default="Nairobi")
    geojson = models.JSONField(help_text="GeoJSON MultiPolygon, WGS-84 longitude/latitude")
    active = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "geofences"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["active"], condition=Q(active=True), name="geofences_one_active"),
        ]

    def __str__(self):
        return self.name


class Position(models.Model):
    """Every point received (history). Unique per device and time (FR-G3)."""

    id = models.BigAutoField(primary_key=True)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="positions")
    device_id = models.CharField(max_length=40)
    recorded_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    lat = models.FloatField()
    lon = models.FloatField()
    speed_kph = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    course = models.IntegerField(null=True, blank=True)
    ignition = models.BooleanField(null=True, blank=True)

    class Meta:
        db_table = "positions"
        ordering = ["-recorded_at"]
        indexes = [models.Index(fields=["vehicle", "-recorded_at"], name="positions_vehicle_time_idx")]
        constraints = [
            models.UniqueConstraint(fields=["device_id", "recorded_at"], name="positions_device_time_unique"),
            models.CheckConstraint(
                condition=Q(lat__gte=-90, lat__lte=90, lon__gte=-180, lon__lte=180), name="positions_coords_range"
            ),
        ]


class GeoState(models.TextChoices):
    UNKNOWN = "unknown", "Unknown"
    INSIDE = "inside", "Inside"
    OUTSIDE = "outside", "Outside"


class VehicleGeoState(models.Model):
    """Live marker and geofence state per vehicle (FR-F3)."""

    vehicle = models.OneToOneField(Vehicle, on_delete=models.CASCADE, primary_key=True, related_name="geo")
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    recorded_at = models.DateTimeField(null=True, blank=True)
    speed_kph = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    course = models.IntegerField(null=True, blank=True)
    ignition = models.BooleanField(null=True, blank=True)
    geo_state = models.CharField(max_length=10, choices=GeoState.choices, default=GeoState.UNKNOWN)
    outside_since = models.DateTimeField(null=True, blank=True)
    outside_points = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_geo_state"
        constraints = [
            models.CheckConstraint(
                condition=Q(geo_state__in=[c.value for c in GeoState]), name="vehicle_geo_state_valid"
            ),
        ]


class Breach(models.Model):
    """A vehicle left the boundary (FR-F4 to FR-F8).

    The red badge shows while the breach is open (still outside) or not yet
    acknowledged by the Owner.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="breaches")
    hire = models.ForeignKey(Hire, on_delete=models.PROTECT, null=True, blank=True, related_name="breaches")
    geofence = models.ForeignKey(Geofence, on_delete=models.PROTECT, related_name="breaches")
    opened_at = models.DateTimeField()
    exit_lat = models.FloatField()
    exit_lon = models.FloatField()
    closed_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    ack_note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "breaches"
        ordering = ["-opened_at"]
        indexes = [models.Index(fields=["vehicle", "-opened_at"], name="breaches_vehicle_time_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["vehicle"], condition=Q(closed_at__isnull=True), name="breaches_one_open_per_vehicle"
            ),
        ]

    @property
    def shows_badge(self) -> bool:
        return self.closed_at is None or self.acknowledged_at is None


class IntegrationState(models.Model):
    """Provider tokens and similar server-only state (e.g. the Protrack token)."""

    key = models.CharField(primary_key=True, max_length=60)
    value = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integration_state"
