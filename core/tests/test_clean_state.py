"""The database starts empty: no sample vehicles, clients, hires, payments,
alerts, GPS records or accounts. Sample data exists only behind an explicit
flag, and can be removed again."""
from io import StringIO
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.models import AuditLog
from core.testing import make_owner, make_staff
from notifications.models import Notification
from rentals.models import Client, Hire, Payment, Vehicle, VehicleStatus
from tracking.models import Breach, Geofence, Position, VehicleGeoState

FLEET_APPS = ("accounts", "core", "rentals", "tracking", "notifications")


class CleanDatabaseTests(TestCase):
    def test_every_table_is_empty_after_migrations(self):
        for app in FLEET_APPS:
            for model in apps.get_app_config(app).get_models():
                with self.subTest(model=model._meta.label):
                    self.assertEqual(model._base_manager.count(), 0)

    def test_no_users_are_created(self):
        self.assertEqual(User.objects.count(), 0)

    def test_dashboard_shows_zero_everywhere(self):
        owner = make_owner()
        self.client.force_login(owner)
        res = self.client.get(reverse("dashboard"))
        self.assertEqual(res.status_code, 200)
        ctx = res.context
        for key in ("on_hire", "available", "open_hires", "due_back", "overdue", "paid_today", "clients", "alerts", "gps_active", "stale"):
            with self.subTest(key=key):
                self.assertEqual(ctx[key], 0)
        self.assertEqual(ctx["attention"], [])
        for stat in ("on_hire", "available", "due_back", "overdue"):
            with self.subTest(stat=stat):
                self.assertContains(res, f'data-stat="{stat}">0<', html=False)

    def test_staff_dashboard_is_also_empty(self):
        self.client.force_login(make_staff())
        res = self.client.get(reverse("dashboard"))
        self.assertEqual(res.context["open_hires"], 0)
        self.assertNotIn("alerts", res.context)

    def test_empty_lists_say_so(self):
        self.client.force_login(make_owner())
        self.assertContains(self.client.get(reverse("vehicles")), "No vehicles yet.")
        self.assertContains(self.client.get(reverse("clients")), "No clients yet.")
        self.assertContains(self.client.get(reverse("hires")), "No hires here.")
        self.assertContains(self.client.get(reverse("alerts")), "No boundary alerts.")

    def test_source_has_no_old_sample_names(self):
        """The previous demo's people must not appear anywhere in the app."""
        names = ["Brian Kiprop", "Aisha Mohamed", "Samuel Mwangi", "Grace Akinyi", "Joseph Ochieng",
                 "Mercy Njeri", "David Kamau", "Wanjiku", "Otieno"]
        root = Path(settings.BASE_DIR)
        sources = [p for d in (*FLEET_APPS, "templates", "static/js", "fleet") for p in (root / d).rglob("*")
                   if p.suffix in {".py", ".html", ".js"} and "tests" not in p.parts]
        self.assertTrue(sources)
        for path in sources:
            text = path.read_text(encoding="utf-8")
            for name in names:
                self.assertNotIn(name, text, f"{name} found in {path}")


class DemoDataTests(TestCase):
    def run_cmd(self, *args):
        out = StringIO()
        call_command("demo_data", *args, stdout=out)
        return out.getvalue()

    @override_settings(ALLOW_DEMO_DATA=False)
    def test_refused_by_default(self):
        with self.assertRaisesMessage(CommandError, "disabled"):
            self.run_cmd("seed", "--confirm")
        self.assertEqual(Vehicle.objects.count(), 0)

    @override_settings(ALLOW_DEMO_DATA=True)
    def test_refused_without_confirm(self):
        with self.assertRaisesMessage(CommandError, "--confirm"):
            self.run_cmd("seed")
        self.assertEqual(Vehicle.objects.count(), 0)

    @override_settings(ALLOW_DEMO_DATA=True)
    def test_seed_without_hires_leaves_every_vehicle_available(self):
        out = self.run_cmd("seed", "--confirm")
        self.assertIn("SAMPLE DATA FOR TESTING ONLY", out)
        self.assertGreater(Vehicle.objects.count(), 0)
        self.assertFalse(Vehicle.objects.exclude(status=VehicleStatus.AVAILABLE).exists())
        self.assertTrue(all(v.is_demo for v in Vehicle.objects.all()))
        self.assertTrue(all(c.is_demo and c.full_name.startswith("Sample Client") for c in Client.objects.all()))
        self.assertEqual(Hire.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(Position.objects.count(), 0)

    @override_settings(ALLOW_DEMO_DATA=True)
    def test_seed_with_hires_then_remove_leaves_nothing(self):
        real_owner = make_owner()
        self.run_cmd("seed", "--confirm", "--with-hires")
        self.assertGreater(Hire.objects.count(), 0)
        self.assertGreater(Payment.objects.count(), 0)
        self.assertGreater(Position.objects.count(), 0)
        self.assertTrue(Breach.objects.exists())
        # Breach messages for sample vehicles never go out.
        from notifications.queue import process_notifications

        process_notifications()
        self.assertFalse(Notification.objects.exclude(status="failed").exists())

        out = self.run_cmd("remove", "--confirm")
        self.assertIn("Sample data removed", out)
        for model in (Vehicle, Client, Hire, Payment, Position, VehicleGeoState, Breach, Notification, Geofence):
            with self.subTest(model=model.__name__):
                self.assertEqual(model._base_manager.count(), 0)
        self.assertEqual(list(User.objects.all()), [real_owner])
        self.assertFalse(AuditLog.objects.filter(entity__in=["vehicles", "clients", "hires", "payments"]).exists())
