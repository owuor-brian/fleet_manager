from django.apps import AppConfig


class RentalsConfig(AppConfig):
    name = "rentals"
    verbose_name = "Rentals"

    def ready(self):
        from core import audit
        from rentals.models import Client, Hire, Payment, Vehicle, VehicleRate

        audit.register(Vehicle, VehicleRate, Client, Hire, Payment)
