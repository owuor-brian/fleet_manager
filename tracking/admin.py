from django.contrib import admin

from core.admin import ReadOnlyAdmin
from tracking.models import Breach, Geofence, Position, VehicleGeoState


@admin.register(Geofence)
class GeofenceAdmin(ReadOnlyAdmin):
    list_display = ("name", "active", "created_by", "created_at")


@admin.register(Breach)
class BreachAdmin(ReadOnlyAdmin):
    list_display = ("vehicle", "opened_at", "closed_at", "acknowledged_at", "acknowledged_by")


@admin.register(Position)
class PositionAdmin(ReadOnlyAdmin):
    list_display = ("vehicle", "device_id", "recorded_at", "lat", "lon", "speed_kph")
    list_filter = ("vehicle",)


@admin.register(VehicleGeoState)
class VehicleGeoStateAdmin(ReadOnlyAdmin):
    list_display = ("vehicle", "geo_state", "recorded_at", "lat", "lon")
