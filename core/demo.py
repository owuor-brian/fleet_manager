"""OPTIONAL SAMPLE DATA, FOR TESTING ONLY.

Nothing here runs automatically: not in migrations, not at start-up. It runs
only through `manage.py demo_data ...`, which refuses unless the environment
sets ALLOW_DEMO_DATA=true and the command is given --confirm.

Every sample vehicle, client and account is flagged is_demo and labelled
"Sample", so `demo_data remove` can take exactly that data away again.
Breach messages for sample vehicles are never sent (notifications.queue).
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.utils import timezone

from accounts.models import Role, User
from core.audit import acting_as, allow_purge
from core.models import AuditLog
from rentals import services as rentals
from rentals.models import Client, Hire, Payment, Vehicle, VehicleRate, VehicleStatus

DEMO_TAG = "(DEMO)"
DEMO_OWNER_EMAIL = "demo-owner@example.invalid"
DEMO_STAFF_EMAIL = "demo-staff@example.invalid"

DEMO_BOUNDARY = {
    "type": "Polygon",
    "coordinates": [[
        [36.665, -1.31], [36.69, -1.245], [36.735, -1.215], [36.79, -1.19], [36.845, -1.17],
        [36.89, -1.165], [36.915, -1.185], [36.97, -1.205], [37.05, -1.23], [37.1, -1.27],
        [37.06, -1.32], [36.98, -1.34], [36.93, -1.35], [36.88, -1.37], [36.83, -1.385],
        [36.77, -1.365], [36.72, -1.375], [36.68, -1.35], [36.665, -1.31],
    ]],
}
YARD = (-1.3005, 36.783)

# plate, make, model, colour, year, KES/day, provider, device
DEMO_VEHICLES = [
    ("KDA 101A", "Toyota", "Axio", "Silver", 2017, 4500, "protrack", "DEMO-358899050000101"),
    ("KCB 220B", "Mazda", "Demio", "Red", 2016, 3500, "protrack", "DEMO-358899050000220"),
    ("KCD 333C", "Nissan", "X-Trail", "Black", 2018, 6000, "protrack", "DEMO-358899050000333"),
    ("KCE 444D", "Toyota", "Land Cruiser Prado", "White", 2019, 12000, "protrack", "DEMO-358899050000444"),
    ("KBZ 555E", "Subaru", "Forester", "Blue", 2015, 5000, "protrack", "DEMO-358899050000555"),
    ("KCF 666F", "Toyota", "Vitz", "White", 2016, 3000, "protrack", "DEMO-358899050000666"),
    ("KCG 777G", "Honda", "Fit", "Grey", 2017, 3200, "gpsgo", "DEMO-GG-77701"),
    ("KCH 888H", "Toyota", "Probox", "White", 2014, 2800, None, None),
]

DEMO_CLIENTS = [(f"Sample Client {c}", f"+25470000{n:04d}") for c, n in zip("ABCDEFG", range(101, 108))]

# Routes for the simulator: device, seconds per loop, offset, speed, [lat, lon] waypoints.
DEMO_ROUTES = [
    # Up Thika Road past the boundary and back, so a breach opens and closes.
    ("DEMO-358899050000101", 480, 60, 65, [
        (-1.2186, 36.8869), (-1.205, 36.905), (-1.19, 36.92), (-1.175, 36.935), (-1.16, 36.95),
        (-1.149, 36.96), (-1.149, 36.96), (-1.16, 36.95), (-1.175, 36.935), (-1.19, 36.92), (-1.205, 36.905),
    ]),
    ("DEMO-358899050000220", 600, 0, 30, [(-1.2676, 36.8108), (-1.263, 36.802), (-1.258, 36.795), (-1.27, 36.79), (-1.28, 36.8)]),
    ("DEMO-358899050000333", 720, 200, 35, [(-1.274, 36.85), (-1.28, 36.865), (-1.29, 36.87), (-1.305, 36.86), (-1.3, 36.845)]),
    ("DEMO-358899050000444", 660, 100, 45, [(-1.3197, 36.7076), (-1.33, 36.72), (-1.34, 36.74), (-1.33, 36.76), (-1.315, 36.735)]),
]


class DemoRefused(Exception):
    pass


def check_allowed(confirm: bool) -> None:
    if not settings.ALLOW_DEMO_DATA:
        raise DemoRefused(
            "Demo data is disabled. It is for test databases only. To use it, set ALLOW_DEMO_DATA=true "
            "in the environment of a test deployment (never production)."
        )
    if not confirm:
        raise DemoRefused("Add --confirm to show you understand this writes sample data to the database.")


@dataclass
class SeedResult:
    accounts: list[tuple[str, str, str]]
    vehicles: int
    clients: int
    hires: int


def _demo_user(email: str, name: str, role: str) -> tuple[User, str | None]:
    user = User.objects.filter(email=email).first()
    if user:
        return user, None
    password = secrets.token_urlsafe(12)
    user = User(email=email, full_name=name, role=role, is_demo=True)
    user.set_password(password)
    user.save()
    return user, password


def seed(with_hires: bool = False, now=None) -> SeedResult:
    """Sample fleet. With with_hires, also sample hires, payments and positions."""
    from tracking.ingest import PositionRecord, ingest_position
    from tracking.models import Geofence
    from tracking.services import set_geofence

    now = now or timezone.now()
    accounts = []
    with transaction.atomic():
        owner, owner_pw = _demo_user(DEMO_OWNER_EMAIL, "Sample Owner (demo)", Role.OWNER)
        staff, staff_pw = _demo_user(DEMO_STAFF_EMAIL, "Sample Staff (demo)", Role.STAFF)
        for user, pw in ((owner, owner_pw), (staff, staff_pw)):
            if pw:
                accounts.append((user.role_label, user.email, pw))

        with acting_as(owner):
            if not Geofence.objects.filter(active=True).exists():
                set_geofence(owner, f"Nairobi County, approximate {DEMO_TAG}", DEMO_BOUNDARY)
            vehicles = {}
            for plate, make, model, colour, year, rate, provider, device in DEMO_VEHICLES:
                v = Vehicle.objects.filter(plate=plate).first()
                if v is None:
                    v = Vehicle(
                        plate=plate, make=make, model=model, colour=colour, year=year,
                        gps_provider=provider, gps_device_id=device,
                        notes="Sample vehicle (demo data, for testing only).", is_demo=True,
                    )
                    rentals.save_vehicle(owner, v)
                    VehicleRate.objects.create(
                        vehicle=v, daily_rate_minor=rate * 100, effective_from=now - timedelta(days=60), set_by=owner
                    )
                vehicles[plate] = v

        with acting_as(staff):
            clients = {}
            for name, phone in DEMO_CLIENTS:
                c = Client.objects.filter(full_name=name, is_demo=True).first()
                if c is None:
                    c = Client(full_name=name, phone=phone, national_id=f"DEMO-{phone[-4:]}",
                               notes="Sample client (demo data, for testing only).", is_demo=True)
                    rentals.save_client(staff, c)
                clients[name] = c

        hires = 0
        if with_hires and not Hire.objects.filter(vehicle__is_demo=True).exists():
            D, H = timedelta(days=1), timedelta(hours=1)

            def start(plate, client, at, notes=""):
                return rentals.create_hire(staff, vehicle=vehicles[plate], client=clients[client], start_at=at, notes=notes)

            def pay(hire, kes, method, ref, at):
                rentals.log_payment(staff, hire, amount_minor=kes * 100, method=method, reference=ref, received_at=at)

            with acting_as(staff):
                done = start("KCF 666F", "Sample Client F", now - 9 * D)
                pay(done, 9000, "mpesa", "DEMOA00001", now - 9 * D + timedelta(minutes=10))
                rentals.close_hire(staff, done, now - 6 * D + H)
                a = start("KDA 101A", "Sample Client A", now - D - 2 * H, "Sample hire.")
                pay(a, 13500, "mpesa", "DEMOA00002", now - D - 2 * H + timedelta(minutes=5))
                pay(a, 4500, "mpesa", "DEMOA00003", now - timedelta(minutes=20))
                g = start("KCB 220B", "Sample Client B", now - 2 * D - H)
                pay(g, 7000, "airtel_money", "DEMO-AM-0004", now - 2 * D - H + timedelta(minutes=3))
                o = start("KCD 333C", "Sample Client C", now - 4 * D - 6 * H)
                pay(o, 12000, "mpesa", "DEMOA00005", now - 4 * D - 6 * H + timedelta(minutes=8))
                pay(o, 6000, "mpesa", "DEMOA00006", now - 3 * D)
                pay(o, 2000, "mpesa", "DEMOA00007", now - 2 * D)
                b = start("KCE 444D", "Sample Client D", now - 6 * H, "Sample corporate hire.")
                pay(b, 60000, "bank_transfer", "DEMO-FT-0008", now - 5 * H)
                r = start("KBZ 555E", "Sample Client E", now - 3 * D)
                pay(r, 10000, "mpesa", "DEMOA00009", now - 3 * D + timedelta(minutes=15))
                pay(r, 10000, "bank_transfer", "DEMO-FT-0010", now - 3 * D + timedelta(minutes=20))
            with acting_as(owner):
                rentals.settle_hire(owner, done, "Sample settlement: paid in full.")
                dup = Payment.objects.get(reference="DEMO-FT-0010")
                rentals.reverse_payment(owner, dup, "Sample reversal: logged twice.")
            hires = 6

            def ingest(device, lat, lon, at, speed=0.0):
                ingest_position(PositionRecord("protrack", device, lat, lon, at, speed, None, speed > 0))

            kcd = "DEMO-358899050000333"
            ingest(kcd, -1.33, 36.88, now - 21 * H, 50)
            ingest(kcd, -1.42, 36.97, now - 20 * H, 70)
            ingest(kcd, -1.43, 36.98, now - 20 * H + timedelta(seconds=90), 40)
            ingest(kcd, -1.44, 36.985, now - 20 * H + timedelta(seconds=180), 0)
            ingest(kcd, -1.33, 36.88, now - 18 * H, 45)
            ingest("DEMO-358899050000555", -1.2195, 36.8865, now - 3 * H, 0)
            ingest("DEMO-358899050000666", YARD[0], YARD[1], now - timedelta(minutes=5), 0)

    return SeedResult(accounts=accounts, vehicles=len(vehicles), clients=len(clients), hires=hires)


def remove() -> dict[str, int]:
    """Delete every sample record and everything that hangs off it."""
    from notifications.models import Notification
    from tracking.models import Breach, Geofence

    counts: dict[str, int] = {}
    with transaction.atomic(), allow_purge():
        demo_vehicles = list(Vehicle.objects.filter(is_demo=True).values_list("pk", flat=True))
        demo_clients = list(Client.objects.filter(is_demo=True).values_list("pk", flat=True))
        demo_users = list(User.objects.filter(is_demo=True).values_list("pk", flat=True))
        hires = list(
            Hire.objects.filter(Q(vehicle__in=demo_vehicles) | Q(client__in=demo_clients)).values_list("pk", "vehicle_id")
        )
        hire_ids = [h for h, _ in hires]
        touched_vehicles = {v for _, v in hires} - set(demo_vehicles)
        breaches = list(Breach.objects.filter(Q(vehicle__in=demo_vehicles) | Q(hire__in=hire_ids)).values_list("pk", flat=True))
        notes = list(Notification.objects.filter(breach__in=breaches).values_list("pk", flat=True))
        payments = list(Payment.objects.filter(hire__in=hire_ids).values_list("pk", flat=True))
        rates = list(VehicleRate.objects.filter(vehicle__in=demo_vehicles).values_list("pk", flat=True))
        fences = list(Geofence.objects.filter(name__endswith=DEMO_TAG).values_list("pk", flat=True))

        counts["notifications"] = Notification.objects.filter(pk__in=notes).delete()[0]
        counts["breaches"] = Breach.objects.filter(pk__in=breaches).delete()[0]
        Payment.objects.filter(pk__in=payments, reverses_payment__isnull=False).delete()
        counts["payments"] = len(payments)
        Payment.objects.filter(pk__in=payments).delete()
        counts["hires"] = Hire.objects.filter(pk__in=hire_ids).delete()[0]
        # A real vehicle hired by a sample client goes back to Available.
        for v in Vehicle.objects.filter(pk__in=touched_vehicles, status=VehicleStatus.ON_HIRE):
            if not Hire.objects.open().filter(vehicle=v).exists():
                v.status = VehicleStatus.AVAILABLE
                v.save()
        VehicleRate.objects.filter(pk__in=rates).delete()
        counts["vehicles"] = Vehicle.objects.filter(pk__in=demo_vehicles).delete()[0]
        counts["clients"] = Client.objects.filter(pk__in=demo_clients).delete()[0]
        removed_fences = []
        for fid in fences:
            try:
                with transaction.atomic():
                    Geofence.objects.filter(pk=fid).delete()
                removed_fences.append(fid)
            except ProtectedError:
                pass
        counts["boundaries"] = len(removed_fences)

        removed_users, kept_users = [], 0
        for uid in demo_users:
            try:
                with transaction.atomic():
                    User.objects.filter(pk=uid).delete()
                removed_users.append(uid)
            except ProtectedError:
                # Referenced by real records: keep the history, block the sign-in.
                u = User.objects.get(pk=uid)
                u.is_active = False
                u.save()
                kept_users += 1
        counts["accounts"] = len(removed_users)
        counts["accounts_disabled"] = kept_users

        ids = {
            "vehicles": demo_vehicles, "clients": demo_clients, "hires": hire_ids, "payments": payments,
            "vehicle_rates": rates, "breaches": breaches, "notifications": notes,
            "geofences": removed_fences, "users": removed_users,
        }
        audit = Q(pk__in=[])
        for entity, pks in ids.items():
            if pks:
                audit |= Q(entity=entity, entity_id__in=[str(p) for p in pks])
        counts["audit_entries"] = AuditLog.objects.filter(audit).delete()[0]
    return counts
