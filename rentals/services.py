"""Every change to hires and payments goes through these functions.

They check the caller's role on the server (FR-R4) and apply the business
rules, inside a transaction with the vehicle or hire row locked, so two people
at the counter cannot hire the same car twice.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.permissions import require_member, require_owner
from core.audit import audited_as_user
from core.formatting import is_valid_mpesa_code, normalise_reference
from core.models import AppSettings
from rentals import hire_time
from rentals.models import Client, Hire, Payment, PaymentMethod, Vehicle, VehicleRate, VehicleStatus

CLOCK_SKEW = timedelta(minutes=5)


class BusinessRuleError(ValidationError):
    """A rule was broken; the message is safe to show to the user."""


def grace_minutes() -> int:
    return AppSettings.load().return_grace_minutes


def with_totals(queryset):
    return queryset.annotate(total_paid=Coalesce(Sum("payments__amount_minor"), Value(0)))


def summarise_hire(hire: Hire, *, now: datetime | None = None, grace: int | None = None) -> hire_time.HireTimeSummary:
    total = getattr(hire, "total_paid", None)
    if total is None:
        total = hire.payments.aggregate(t=Sum("amount_minor"))["t"] or 0
    return hire_time.summarise(
        start_at=hire.start_at,
        daily_rate_minor=hire.daily_rate_minor,
        total_paid_minor=total,
        grace_minutes=grace_minutes() if grace is None else grace,
        now=now or timezone.now(),
        returned_at=hire.returned_at,
        days_charged=hire.days_charged,
        cancelled_at=hire.cancelled_at,
    )


def hires_with_summaries(queryset, now: datetime | None = None):
    now = now or timezone.now()
    grace = grace_minutes()
    rows = with_totals(queryset.select_related("vehicle", "client"))
    return [(h, summarise_hire(h, now=now, grace=grace)) for h in rows]


# ---------------------------------------------------------------------------
# Vehicles and rates (owner only)
# ---------------------------------------------------------------------------
@audited_as_user
def set_rate(user, vehicle: Vehicle, daily_rate_minor: int) -> VehicleRate:
    require_owner(user)
    if not daily_rate_minor or daily_rate_minor <= 0:
        raise BusinessRuleError("Enter the daily rate, e.g. 4,000.")
    return VehicleRate.objects.create(vehicle=vehicle, daily_rate_minor=daily_rate_minor, set_by=user)


@audited_as_user
def save_vehicle(user, vehicle: Vehicle) -> Vehicle:
    require_owner(user)
    with transaction.atomic():
        if not vehicle._state.adding:
            current = Vehicle.objects.select_for_update().get(pk=vehicle.pk)
            has_open_hire = Hire.objects.open().filter(vehicle=vehicle).exists()
            if has_open_hire and vehicle.status != VehicleStatus.ON_HIRE:
                raise BusinessRuleError("The status changes when the hire is returned.")
            if not has_open_hire and vehicle.status == VehicleStatus.ON_HIRE and current.status != VehicleStatus.ON_HIRE:
                raise BusinessRuleError("A vehicle goes on hire only by starting a hire.")
        elif vehicle.status == VehicleStatus.ON_HIRE:
            raise BusinessRuleError("A new vehicle starts as Available. Start a hire to put it on hire.")
        try:
            with transaction.atomic():
                vehicle.save()
        except IntegrityError as exc:
            raise BusinessRuleError(_friendly_integrity(exc)) from exc
    return vehicle


# ---------------------------------------------------------------------------
# Clients (staff and owner)
# ---------------------------------------------------------------------------
@audited_as_user
def save_client(user, client: Client) -> Client:
    require_member(user)
    if client._state.adding:
        client.created_by = user
    try:
        with transaction.atomic():
            client.save()
    except IntegrityError as exc:
        raise BusinessRuleError(_friendly_integrity(exc)) from exc
    return client


# ---------------------------------------------------------------------------
# Hires
# ---------------------------------------------------------------------------
@audited_as_user
def create_hire(user, *, vehicle: Vehicle, client: Client, start_at: datetime, notes: str = "") -> Hire:
    """Start a hire (FR-H1 to FR-H3). The rate is copied from the vehicle."""
    require_member(user)
    now = timezone.now()
    if start_at > now + CLOCK_SKEW:
        raise BusinessRuleError("Hire start cannot be in the future.")
    with transaction.atomic():
        locked = Vehicle.objects.select_for_update().get(pk=vehicle.pk)
        if locked.status != VehicleStatus.AVAILABLE:
            raise BusinessRuleError(f"Vehicle is not available for hire (status: {locked.status_label}).")
        rate = locked.current_rate_minor(at=now)
        if rate is None:
            raise BusinessRuleError("This vehicle has no daily rate yet. Ask the owner to set one.")
        hire = Hire(
            vehicle=locked,
            client=client,
            start_at=start_at,
            daily_rate_minor=rate,
            notes=notes.strip(),
            created_by=user,
        )
        try:
            with transaction.atomic():
                hire.save()
        except IntegrityError as exc:
            raise BusinessRuleError("This vehicle already has an open hire.") from exc
        locked.status = VehicleStatus.ON_HIRE
        locked.save()
    return hire


@audited_as_user
def close_hire(user, hire: Hire, returned_at: datetime) -> Hire:
    """Record the return (FR-H4, FR-T6). Staff and owner."""
    require_member(user)
    with transaction.atomic():
        h = Hire.objects.select_for_update().get(pk=hire.pk)
        if h.cancelled_at:
            raise BusinessRuleError("This hire was cancelled.")
        if h.returned_at:
            raise BusinessRuleError("Hire is already closed.")
        if returned_at <= h.start_at:
            raise BusinessRuleError("Return time must be after the start.")
        if returned_at > timezone.now() + CLOCK_SKEW:
            raise BusinessRuleError("Return time cannot be in the future.")
        h.returned_at = returned_at
        h.days_charged = hire_time.days_charged_at(h.start_at, returned_at, grace_minutes())
        h.save()
        _release_vehicle(h.vehicle_id)
    return h


@audited_as_user
def settle_hire(user, hire: Hire, note: str) -> Hire:
    """Owner records how the final balance was settled (FR-P5b)."""
    require_owner(user)
    note = (note or "").strip()
    if not note:
        raise BusinessRuleError("A settlement note is required.")
    with transaction.atomic():
        h = Hire.objects.select_for_update().get(pk=hire.pk)
        if not h.returned_at or h.settled_at:
            raise BusinessRuleError("Hire must be returned and not yet settled.")
        h.settled_at = timezone.now()
        h.settled_by = user
        h.settlement_note = note
        h.save()
    return h


@audited_as_user
def cancel_hire(user, hire: Hire, reason: str) -> Hire:
    """Owner cancels a hire started by mistake. Only with no money on it."""
    require_owner(user)
    reason = (reason or "").strip()
    if not reason:
        raise BusinessRuleError("Give a reason. It is kept in the audit log.")
    with transaction.atomic():
        h = Hire.objects.select_for_update().get(pk=hire.pk)
        if not h.is_open:
            raise BusinessRuleError("Only an open hire can be cancelled.")
        paid = h.payments.aggregate(t=Sum("amount_minor"))["t"] or 0
        if paid != 0:
            raise BusinessRuleError("This hire has payments. Reverse them first, or record a return instead.")
        h.cancelled_at = timezone.now()
        h.cancelled_by = user
        h.cancel_reason = reason
        h.save()
        _release_vehicle(h.vehicle_id)
    return h


def _release_vehicle(vehicle_id) -> None:
    v = Vehicle.objects.select_for_update().get(pk=vehicle_id)
    if v.status == VehicleStatus.ON_HIRE:
        v.status = VehicleStatus.AVAILABLE
        v.save()


# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------
def validate_payment_fields(amount_minor: int | None, method: str, reference: str) -> str:
    """Returns the normalised reference, or raises with a friendly message."""
    if not amount_minor or amount_minor <= 0:
        raise BusinessRuleError("Enter the amount received, e.g. 4,000.")
    if method not in PaymentMethod.values:
        raise BusinessRuleError("Choose a payment method.")
    ref = normalise_reference(reference)
    if not ref:
        raise BusinessRuleError("The payment reference is required.")
    if method == PaymentMethod.MPESA and not is_valid_mpesa_code(ref):
        raise BusinessRuleError("M-Pesa codes are 10 letters and digits, e.g. QGH7K2LM9P.")
    return ref


@audited_as_user
def log_payment(user, hire: Hire, *, amount_minor: int, method: str, reference: str, received_at: datetime) -> Payment:
    """Log money received (FR-P1 to FR-P3). Staff and owner."""
    require_member(user)
    ref = validate_payment_fields(amount_minor, method, reference)
    if received_at > timezone.now() + CLOCK_SKEW:
        raise BusinessRuleError("Payment date cannot be in the future.")
    try:
        with transaction.atomic():
            current = Hire.objects.select_for_update().only("cancelled_at").get(pk=hire.pk)
            if current.cancelled_at:
                raise BusinessRuleError("This hire was cancelled.")
            return Payment.objects.create(
                hire=hire,
                amount_minor=amount_minor,
                method=method,
                reference=ref,
                received_at=received_at,
                logged_by=user,
            )
    except IntegrityError as exc:
        raise BusinessRuleError(_friendly_integrity(exc)) from exc


@audited_as_user
def reverse_payment(user, payment: Payment, reason: str) -> Payment:
    """Owner reverses a mistaken payment with a negative entry (FR-P6)."""
    require_owner(user)
    reason = (reason or "").strip()
    if not reason:
        raise BusinessRuleError("Give a reason. It is kept in the audit log.")
    if payment.reverses_payment_id:
        raise BusinessRuleError("A reversal cannot be reversed.")
    try:
        with transaction.atomic():
            return Payment.objects.create(
                hire_id=payment.hire_id,
                amount_minor=-payment.amount_minor,
                method=payment.method,
                reference=payment.reference,
                received_at=timezone.now(),
                logged_by=user,
                reverses_payment=payment,
                reason=reason,
            )
    except IntegrityError as exc:
        raise BusinessRuleError("This payment has already been reversed.") from exc


def _friendly_integrity(exc: IntegrityError) -> str:
    text = str(exc)
    if "payments_unique_reference" in text or ("payments" in text and "reference" in text and "UNIQUE" in text):
        return "That payment reference has already been logged."
    if "plate" in text:
        return "A vehicle with that plate already exists."
    if "gps_device_id" in text:
        return "That tracker is already linked to another vehicle."
    if "hires_one_open_per_vehicle" in text or "hires.vehicle_id" in text:
        return "This vehicle already has an open hire."
    if "phone" in text:
        return "Enter a Kenyan mobile number, e.g. 0712 345 678."
    return "That could not be saved. Check the details and try again."
