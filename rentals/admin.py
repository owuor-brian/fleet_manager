from django.contrib import admin

from core.admin import ReadOnlyAdmin
from rentals.models import Client, Hire, Payment, Vehicle, VehicleRate


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("plate", "make", "model", "status", "gps_provider", "gps_device_id")
    list_filter = ("status", "gps_provider")
    search_fields = ("plate", "gps_device_id")
    # Status changes through hires and the Vehicles page, which check the rules.
    readonly_fields = ("status", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("full_name", "phone", "national_id", "licence_number", "created_at")
    search_fields = ("full_name", "phone", "national_id", "licence_number")
    readonly_fields = ("created_by", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(VehicleRate)
class VehicleRateAdmin(ReadOnlyAdmin):
    list_display = ("vehicle", "daily_rate_minor", "effective_from", "set_by")


@admin.register(Hire)
class HireAdmin(ReadOnlyAdmin):
    list_display = ("vehicle", "client", "start_at", "returned_at", "cancelled_at", "daily_rate_minor", "days_charged")
    list_filter = ("returned_at", "cancelled_at")
    search_fields = ("vehicle__plate", "client__full_name", "client__phone")


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ("hire", "amount_minor", "method", "reference", "received_at", "logged_by", "reverses_payment")
    list_filter = ("method",)
    search_fields = ("reference",)
