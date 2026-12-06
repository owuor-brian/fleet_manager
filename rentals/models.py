"""Vehicles, rates, clients, hires and payments.

Money is integer KES cents. Times are stored in UTC. Business rules that must
hold whatever the caller does are database constraints; the rest live in
rentals/services.py, which every view goes through.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.utils import timezone

from accounts.models import PHONE_REGEX
from core.models import AppendOnlyModel


class VehicleStatus(models.TextChoices):
    AVAILABLE = "available", "Available"
    ON_HIRE = "on_hire", "On hire"
    MAINTENANCE = "maintenance", "Maintenance"
    ARCHIVED = "archived", "Archived"


class GpsProvider(models.TextChoices):
    PROTRACK = "protrack", "Protrack"
    GPSGO = "gpsgo", "gps-go.com"


class PaymentMethod(models.TextChoices):
    MPESA = "mpesa", "M-Pesa"
    AIRTEL_MONEY = "airtel_money", "Airtel Money"
    BANK_TRANSFER = "bank_transfer", "Bank transfer"


class Vehicle(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plate = models.CharField(max_length=12, unique=True)
    make = models.CharField(max_length=60)
    model = models.CharField(max_length=60)
    colour = models.CharField(max_length=30, blank=True, default="")
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    # Every vehicle starts Available; On hire is set only by starting a hire.
    status = models.CharField(max_length=12, choices=VehicleStatus.choices, default=VehicleStatus.AVAILABLE)
    gps_provider = models.CharField(max_length=10, choices=GpsProvider.choices, null=True, blank=True)
    gps_device_id = models.CharField(max_length=40, unique=True, null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_demo = models.BooleanField(default=False, editable=False)

    class Meta:
        db_table = "vehicles"
        ordering = ["plate"]
        constraints = [
            models.CheckConstraint(
                condition=Q(plate__regex=r"^[A-Z0-9][A-Z0-9 -]{1,10}[A-Z0-9]$"), name="vehicles_plate_format"
            ),
            models.CheckConstraint(
                condition=Q(year__isnull=True) | Q(year__gte=1980, year__lte=2100), name="vehicles_year_range"
            ),
            models.CheckConstraint(
                condition=Q(status__in=[c.value for c in VehicleStatus]), name="vehicles_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(gps_provider__isnull=True, gps_device_id__isnull=True)
                | Q(gps_provider__in=[c.value for c in GpsProvider], gps_device_id__isnull=False),
                name="vehicles_tracker_pair",
            ),
        ]

    def __str__(self):
        return f"{self.plate} · {self.make} {self.model}"

    @property
    def status_label(self) -> str:
        return VehicleStatus(self.status).label

    def current_rate_minor(self, at=None) -> int | None:
        return (
            self.rates.filter(effective_from__lte=at or timezone.now())
            .order_by("-effective_from", "-created_at")
            .values_list("daily_rate_minor", flat=True)
            .first()
        )


class VehicleRate(models.Model):
    """Each vehicle's daily rate, with history (FR-V4). Owner-only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="rates")
    daily_rate_minor = models.BigIntegerField()
    effective_from = models.DateTimeField(default=timezone.now)
    set_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_rates"
        ordering = ["-effective_from", "-created_at"]
        indexes = [models.Index(fields=["vehicle", "-effective_from"], name="vehicle_rates_current_idx")]
        constraints = [models.CheckConstraint(condition=Q(daily_rate_minor__gt=0), name="vehicle_rates_positive")]


class Client(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=13, help_text="Needed for boundary warnings by SMS")
    national_id = models.CharField(max_length=30, blank=True, default="")
    licence_number = models.CharField(max_length=30, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    is_demo = models.BooleanField(default=False, editable=False)

    class Meta:
        db_table = "clients"
        ordering = ["full_name"]
        indexes = [models.Index(Lower("full_name"), name="clients_name_lower_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(full_name__regex=r"\S"), name="clients_name_not_blank"),
            models.CheckConstraint(condition=Q(phone__regex=PHONE_REGEX), name="clients_phone_kenyan"),
        ]

    def __str__(self):
        return self.full_name


class OpenHireQuerySet(models.QuerySet):
    def open(self):
        return self.filter(returned_at__isnull=True, cancelled_at__isnull=True)


class Hire(models.Model):
    """One vehicle to one client from start to return (FR-H1 to FR-H4).

    The daily rate is copied from the vehicle when the hire starts (FR-H2) by
    rentals.services.create_hire; callers cannot choose it.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="hires")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="hires")
    start_at = models.DateTimeField()
    daily_rate_minor = models.BigIntegerField()
    returned_at = models.DateTimeField(null=True, blank=True)
    days_charged = models.PositiveIntegerField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    settled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    settlement_note = models.TextField(blank=True, default="")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancel_reason = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = OpenHireQuerySet.as_manager()

    class Meta:
        db_table = "hires"
        ordering = ["-start_at"]
        indexes = [models.Index(fields=["client"], name="hires_client_idx")]
        constraints = [
            # FR-H3: one open hire per vehicle, enforced by the database.
            models.UniqueConstraint(
                fields=["vehicle"],
                condition=Q(returned_at__isnull=True, cancelled_at__isnull=True),
                name="hires_one_open_per_vehicle",
            ),
            models.CheckConstraint(condition=Q(daily_rate_minor__gt=0), name="hires_rate_positive"),
            models.CheckConstraint(
                condition=Q(returned_at__isnull=True) | Q(returned_at__gt=F("start_at")),
                name="hires_return_after_start",
            ),
            models.CheckConstraint(
                condition=Q(returned_at__isnull=True, days_charged__isnull=True)
                | Q(returned_at__isnull=False, days_charged__gte=1),
                name="hires_days_charged_on_return",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True) | Q(returned_at__isnull=True),
                name="hires_not_both_cancelled_and_returned",
            ),
            models.CheckConstraint(
                condition=Q(settled_at__isnull=True) | Q(returned_at__isnull=False),
                name="hires_settle_after_return",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True) | Q(cancel_reason__regex=r"\S"),
                name="hires_cancel_needs_reason",
            ),
        ]

    def __str__(self):
        return f"{self.vehicle.plate} · {self.client.full_name}"

    @property
    def is_open(self) -> bool:
        return self.returned_at is None and self.cancelled_at is None


class Payment(AppendOnlyModel):
    """Append-only (FR-P6). Mistakes are fixed by an owner-only reversal row."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hire = models.ForeignKey(Hire, on_delete=models.PROTECT, related_name="payments")
    amount_minor = models.BigIntegerField()
    method = models.CharField(max_length=15, choices=PaymentMethod.choices)
    reference = models.CharField(max_length=40)
    received_at = models.DateTimeField(default=timezone.now)
    logged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    logged_at = models.DateTimeField(auto_now_add=True)
    reverses_payment = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by"
    )
    reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "payments"
        ordering = ["-received_at", "-logged_at"]
        indexes = [models.Index(fields=["hire"], name="payments_hire_idx")]
        constraints = [
            # FR-P2: the same transaction cannot be logged twice.
            models.UniqueConstraint(
                fields=["method", "reference"],
                condition=Q(reverses_payment__isnull=True),
                name="payments_unique_reference",
            ),
            models.CheckConstraint(
                condition=Q(reverses_payment__isnull=True, amount_minor__gt=0)
                | Q(reverses_payment__isnull=False, amount_minor__lt=0, reason__regex=r"\S"),
                name="payments_amount_sign",
            ),
            models.CheckConstraint(
                condition=~Q(method="mpesa") | Q(reverses_payment__isnull=False) | Q(reference__regex=r"^[A-Z0-9]{10}$"),
                name="payments_mpesa_code_format",
            ),
            models.CheckConstraint(condition=Q(reference__regex=r"^\S+$"), name="payments_reference_required"),
            models.CheckConstraint(
                condition=Q(method__in=[c.value for c in PaymentMethod]), name="payments_method_valid"
            ),
        ]

    def __str__(self):
        return f"{self.amount_minor} {self.method} {self.reference}"

    @property
    def method_label(self) -> str:
        return PaymentMethod(self.method).label
