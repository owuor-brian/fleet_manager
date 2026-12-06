from django.apps import AppConfig


class TrackingConfig(AppConfig):
    name = "tracking"
    verbose_name = "GPS tracking"

    def ready(self):
        from core import audit
        from tracking.models import Breach, Geofence

        audit.register(Geofence, Breach)
