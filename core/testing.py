"""Factories for tests. Test data only exists inside each test's transaction."""
from __future__ import annotations

import itertools
from datetime import timedelta

from django.utils import timezone

from accounts.models import Role, User
from core.audit import acting_as
from rentals import services
from rentals.models import Client, Vehicle, VehicleRate

RATE = 400_000  # KES 4,000.00 in cents
NAIROBI_BOX = {
    "type": "Polygon",
    "coordinates": [[[36.65, -1.45], [37.10, -1.45], [37.10, -1.15], [36.65, -1.15], [36.65, -1.45]]],
}
INSIDE = (-1.2921, 36.8219)
OUTSIDE = (-1.0, 37.2)

_seq = itertools.count(100)


def make_user(role=Role.STAFF, phone=None, **extra) -> User:
    n = next(_seq)
    return User.objects.create_user(
        email=f"user{n}@test.invalid",
        password="correct-horse-battery-staple",
        full_name=extra.pop("full_name", f"Test {role} {n}"),
        role=role,
        phone=phone,
        **extra,
    )


def make_owner(**kw) -> User:
    return make_user(Role.OWNER, **kw)


def make_staff(**kw) -> User:
    return make_user(Role.STAFF, **kw)


def make_vehicle(owner: User, rate: int | None = RATE, device: str | None = None, provider="protrack") -> Vehicle:
    n = next(_seq)
    with acting_as(owner):
        v = services.save_vehicle(
            owner,
            Vehicle(
                plate=f"KTE {n}T",
                make="Toyota",
                model="Axio",
                gps_provider=provider if device else None,
                gps_device_id=device,
            ),
        )
        if rate:
            VehicleRate.objects.create(
                vehicle=v, daily_rate_minor=rate, effective_from=timezone.now() - timedelta(days=1), set_by=owner
            )
    return v


def make_client(user: User, phone="+254722000002") -> Client:
    n = next(_seq)
    with acting_as(user):
        return services.save_client(user, Client(full_name=f"Test Client {n}", phone=phone))


def make_hire(user: User, vehicle: Vehicle, client: Client, hours_ago: float = 1):
    with acting_as(user):
        return services.create_hire(
            user, vehicle=vehicle, client=client, start_at=timezone.now() - timedelta(hours=hours_ago)
        )


_refs = itertools.count(1)


def pay(user: User, hire, amount: int, method="mpesa", reference=None, received_at=None):
    ref = reference or f"QA{next(_refs):08d}"
    with acting_as(user):
        return services.log_payment(
            user, hire, amount_minor=amount, method=method, reference=ref, received_at=received_at or timezone.now()
        )
