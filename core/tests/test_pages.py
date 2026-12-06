"""Every page renders, private pages need a sign-in, owner pages refuse staff,
PWA routes work, the audit log is written and cannot be changed."""
from datetime import timedelta
from unittest import skipUnless

from django.db import DatabaseError, connection, transaction
from django.test import Client as HttpClient
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import OwnerRequiredError, Role, User
from core.audit import acting_as
from core.models import AppendOnlyError, AuditLog
from core.testing import RATE, make_client, make_hire, make_owner, make_staff, make_vehicle, pay
from rentals.models import Hire, Vehicle, VehicleStatus


class Fixture(TestCase):
    def setUp(self):
        self.owner = make_owner(phone="+254711000001")
        self.staff = make_staff()
        self.vehicle = make_vehicle(self.owner, device="D-1")
        self.client_rec = make_client(self.staff)
        self.hire = make_hire(self.staff, self.vehicle, self.client_rec, hours_ago=25)
        self.payment = pay(self.staff, self.hire, RATE)


class AuthenticationTests(Fixture):
    PRIVATE = [
        "dashboard", "hires", "hire_new", "vehicles", "clients", "client_new", "map", "map_live", "alerts",
        "geofence", "reports", "audit", "settings", "account", "people", "person_new", "vehicle_new",
    ]

    def test_private_pages_redirect_to_sign_in(self):
        for name in self.PRIVATE:
            with self.subTest(name=name):
                res = self.client.get(reverse(name))
                self.assertEqual(res.status_code, 302)
                self.assertTrue(res["Location"].startswith(reverse("login")))
        res = self.client.get(reverse("hire_detail", args=[self.hire.pk]))
        self.assertEqual(res.status_code, 302)

    def test_sign_in_with_email(self):
        res = self.client.post(reverse("login"), {"username": self.staff.email.upper(), "password": "correct-horse-battery-staple"})
        self.assertRedirects(res, reverse("dashboard"))

    def test_wrong_password_and_disabled_account(self):
        res = self.client.post(reverse("login"), {"username": self.staff.email, "password": "nope"})
        self.assertContains(res, "Wrong email or password.")
        self.staff.is_active = False
        self.staff.save()
        res = self.client.post(reverse("login"), {"username": self.staff.email, "password": "correct-horse-battery-staple"})
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_disabled_user_loses_access_at_once(self):
        self.client.force_login(self.staff)
        self.staff.is_active = False
        self.staff.save()
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_logout_is_post_and_clears_site_cache(self):
        self.client.force_login(self.staff)
        res = self.client.post(reverse("logout"))
        self.assertEqual(res["Clear-Site-Data"], '"cache"')
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_private_pages_are_not_cached(self):
        self.client.force_login(self.staff)
        self.assertIn("no-store", self.client.get(reverse("hires"))["Cache-Control"])

    def test_csrf_is_enforced_on_mutations(self):
        c = HttpClient(enforce_csrf_checks=True)
        c.force_login(self.staff)
        res = c.post(reverse("client_new"), {"full_name": "X", "phone": "0712345678"})
        self.assertEqual(res.status_code, 403)

    def test_createsuperuser_makes_an_owner(self):
        u = User.objects.create_superuser(email="Boss@Example.invalid", password="x" * 12, full_name="Boss")
        self.assertEqual((u.email, u.role, u.is_owner, u.is_staff), ("boss@example.invalid", Role.OWNER, True, True))


class RolePermissionTests(Fixture):
    OWNER_GET = ["map", "map_live", "alerts", "geofence", "reports", "audit", "settings", "people", "person_new", "vehicle_new"]

    def test_staff_gets_403_on_owner_pages(self):
        self.client.force_login(self.staff)
        for name in self.OWNER_GET:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        for url in (reverse("vehicle_edit", args=[self.vehicle.pk]), reverse("vehicle_rate", args=[self.vehicle.pk]),
                    reverse("person_edit", args=[self.owner.pk])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_staff_cannot_post_owner_actions(self):
        self.client.force_login(self.staff)
        posts = [
            (reverse("payment_reverse", args=[self.payment.pk]), {"reason": "x"}),
            (reverse("hire_cancel", args=[self.hire.pk]), {"reason": "x"}),
            (reverse("hire_settle", args=[self.hire.pk]), {"note": "x"}),
            (reverse("vehicle_rate", args=[self.vehicle.pk]), {"amount": "1"}),
            (reverse("vehicle_new"), {"plate": "KZZ 1Z", "make": "a", "model": "b", "status": "available"}),
            (reverse("geofence"), {"name": "x", "geojson": "{}"}),
            (reverse("settings"), {"section": "general", "general-company_name": "x"}),
            (reverse("person_new"), {"email": "a@b.invalid"}),
            (reverse("person_edit", args=[self.staff.pk]), {"role": "owner", "is_active": "on"}),
        ]
        for url, data in posts:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, data).status_code, 403)
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.role, Role.STAFF)
        self.assertFalse(Vehicle.objects.filter(plate="KZZ 1Z").exists())

    def test_staff_do_not_see_tracker_or_alerts_in_lists(self):
        self.client.force_login(self.staff)
        res = self.client.get(reverse("vehicles"))
        self.assertNotContains(res, "D-1")
        self.assertNotContains(res, "Rate</a>")
        nav = self.client.get(reverse("dashboard"))
        self.assertNotContains(nav, 'href="/map/"')
        self.assertNotContains(nav, "Boundary alerts")

    def test_staff_can_do_counter_work(self):
        self.client.force_login(self.staff)
        res = self.client.post(reverse("client_new"), {"full_name": "New Person", "phone": "0712 345 678"})
        self.assertEqual(res.status_code, 302)
        res = self.client.post(
            reverse("hire_payment", args=[self.hire.pk]),
            {"amount": "4,000", "method": "mpesa", "reference": "qgh7k2lm9x", "received_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M")},
        )
        self.assertEqual(res.status_code, 302)
        self.assertTrue(self.hire.payments.filter(reference="QGH7K2LM9X").exists())

    def test_last_owner_cannot_be_demoted_or_disabled(self):
        self.owner.role = Role.STAFF
        with self.assertRaises(OwnerRequiredError):
            self.owner.save()
        self.owner.refresh_from_db()
        self.owner.is_active = False
        with self.assertRaises(OwnerRequiredError):
            self.owner.save()
        self.owner.refresh_from_db()
        self.client.force_login(self.owner)
        res = self.client.post(reverse("person_edit", args=[self.owner.pk]), {"full_name": "O", "role": "staff"})
        self.assertContains(res, "at least one active owner")
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.role, Role.OWNER)

    def test_owner_manages_people(self):
        self.client.force_login(self.owner)
        res = self.client.post(reverse("person_new"), {
            "email": "New@Staff.invalid", "full_name": "New", "phone": "0711 222 333", "role": "staff",
            "password1": "a-long-enough-password", "password2": "a-long-enough-password",
        })
        self.assertEqual(res.status_code, 302)
        u = User.objects.get(email="new@staff.invalid")
        self.assertEqual((u.role, u.phone, u.is_superuser), (Role.STAFF, "+254711222333", False))
        self.assertTrue(u.check_password("a-long-enough-password"))


class HireFlowViewTests(Fixture):
    def test_new_hire_with_first_payment(self):
        v = make_vehicle(self.owner)
        self.client.force_login(self.staff)
        now = timezone.localtime().strftime("%Y-%m-%dT%H:%M")
        res = self.client.post(reverse("hire_new"), {
            "vehicle": v.pk, "client": self.client_rec.pk, "start_at": now, "with_payment": "on",
            "amount": "6,000", "method": "mpesa", "reference": "ABCDE12345", "received_at": now, "notes": "",
        })
        hire = Hire.objects.get(vehicle=v)
        self.assertRedirects(res, reverse("hire_detail", args=[hire.pk]))
        v.refresh_from_db()
        self.assertEqual(v.status, VehicleStatus.ON_HIRE)
        page = self.client.get(reverse("hire_detail", args=[hire.pk]))
        self.assertContains(page, "KES 2,000")  # credit

    def test_new_hire_form_offers_only_available_vehicles(self):
        self.client.force_login(self.staff)
        res = self.client.get(reverse("hire_new"))
        self.assertNotIn(self.vehicle, list(res.context["form"].fields["vehicle"].queryset))

    def test_return_and_settle_through_views(self):
        self.client.force_login(self.staff)
        res = self.client.post(reverse("hire_return", args=[self.hire.pk]),
                               {"returned_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M")})
        self.assertEqual(res.status_code, 302)
        self.hire.refresh_from_db()
        self.assertEqual(self.hire.days_charged, 1)  # 25 h in: inside the grace
        self.client.force_login(self.owner)
        self.client.post(reverse("hire_settle", args=[self.hire.pk]), {"note": "Paid"})
        self.hire.refresh_from_db()
        self.assertIsNotNone(self.hire.settled_at)

    def test_bad_payment_shows_error(self):
        self.client.force_login(self.staff)
        res = self.client.post(reverse("hire_payment", args=[self.hire.pk]), {"amount": "x", "method": "mpesa", "reference": "1"})
        self.assertEqual(res.status_code, 400)
        self.assertContains(res, "e.g. 4,000", status_code=400)


class TemplateRenderingTests(Fixture):
    def test_every_page_renders_for_owner(self):
        from tracking.ingest import PositionRecord, ingest_position

        ingest_position(PositionRecord("protrack", "D-1", -1.29, 36.82, timezone.now() - timedelta(minutes=1)))
        self.client.force_login(self.owner)
        urls = [reverse(n) for n in ("dashboard", "hires", "hire_new", "vehicles", "clients", "client_new", "map",
                                     "alerts", "geofence", "reports", "audit", "settings", "account", "people",
                                     "person_new", "vehicle_new")]
        urls += [
            reverse("hire_detail", args=[self.hire.pk]),
            reverse("vehicle_edit", args=[self.vehicle.pk]),
            reverse("vehicle_rate", args=[self.vehicle.pk]),
            reverse("client_edit", args=[self.client_rec.pk]),
            reverse("person_edit", args=[self.staff.pk]),
            reverse("hires") + "?state=overdue",
            reverse("hires") + "?state=returned",
            reverse("alerts") + "?all=1",
            reverse("audit") + "?entity=payments&actor=system",
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_every_staff_page_renders(self):
        self.client.force_login(self.staff)
        for url in (reverse("dashboard"), reverse("hires"), reverse("hire_new"), reverse("vehicles"),
                    reverse("clients"), reverse("account"), reverse("hire_detail", args=[self.hire.pk])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_output_is_escaped(self):
        c = make_client(self.staff)
        c.full_name = "<script>alert(1)</script>"
        c.save()
        self.client.force_login(self.staff)
        res = self.client.get(reverse("clients"))
        self.assertNotContains(res, "<script>alert(1)</script>")
        self.assertContains(res, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_security_headers(self):
        self.client.force_login(self.staff)
        res = self.client.get(reverse("dashboard"))
        self.assertIn("script-src 'self'", res["Content-Security-Policy"])
        self.assertEqual(res["X-Frame-Options"], "DENY")

    def test_reports_csv(self):
        self.client.force_login(self.owner)
        today = timezone.localdate().isoformat()
        res = self.client.get(reverse("reports"), {"date_from": today, "date_to": today, "format": "csv"})
        self.assertEqual(res["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(self.vehicle.plate, res.content.decode())
        self.assertIn("4000.00", res.content.decode())


class PwaTests(TestCase):
    def test_manifest(self):
        res = self.client.get("/manifest.webmanifest")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/manifest+json")
        data = res.json()
        self.assertEqual(data["display"], "standalone")
        self.assertTrue(all(i["src"].startswith("/static/") for i in data["icons"]))

    def test_service_worker(self):
        res = self.client.get("/sw.js")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res["Content-Type"].startswith("application/javascript"))
        self.assertEqual(res["Service-Worker-Allowed"], "/")
        body = res.content.decode()
        self.assertIn("/static/css/app.css", body)
        self.assertIn("/offline/", body)
        self.assertNotIn("/hires", body)  # private pages are never cached

    def test_offline_page_is_public_and_private_free(self):
        owner = make_owner(full_name="Very Private Name")
        self.client.force_login(owner)
        res = self.client.get("/offline/")
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, "Very Private Name")

    def test_static_shell_files_exist(self):
        from django.contrib.staticfiles import finders

        for path in ("css/app.css", "js/app.js", "js/map.js", "js/geofence.js", "icons/icon-192.png",
                     "icons/icon-512.png", "vendor/leaflet/leaflet.js", "vendor/geoman/leaflet-geoman.min.js"):
            with self.subTest(path=path):
                self.assertIsNotNone(finders.find(path))

    def test_health(self):
        self.assertEqual(self.client.get("/healthz/").json(), {"ok": True})


class AuditLogTests(Fixture):
    def test_changes_are_recorded_with_the_actor(self):
        p = AuditLog.objects.get(entity="payments", action="insert")
        self.assertEqual((p.actor_kind, p.actor_id), ("user", self.staff.pk))
        h = AuditLog.objects.get(entity="hires", action="insert")
        self.assertEqual(h.after["daily_rate_minor"], RATE)
        self.assertTrue(AuditLog.objects.filter(entity="vehicles", action="update").exists())  # went on hire
        self.assertTrue(AuditLog.objects.filter(entity="vehicle_rates", actor_id=self.owner.pk).exists())

    def test_requests_are_attributed_to_the_signed_in_user(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("settings"), {"section": "general", "general-company_name": "Acme Car Hire",
                                               "general-return_grace_minutes": 120, "general-stale_after_minutes": 10,
                                               "general-location_retention_days": 90, "general-breach_min_points": 2,
                                               "general-breach_min_seconds": 60})
        entry = AuditLog.objects.filter(entity="app_settings").latest("id")
        self.assertEqual(entry.actor_id, self.owner.pk)

    def test_update_records_before_and_after(self):
        with acting_as(self.staff):
            self.client_rec.notes = "VIP"
            self.client_rec.save()
        e = AuditLog.objects.filter(entity="clients", action="update").latest("id")
        self.assertEqual(e.changed_keys(), ["notes"])
        self.assertEqual((e.before["notes"], e.after["notes"]), ("", "VIP"))

    def test_passwords_never_reach_the_audit_log(self):
        self.staff.set_password("another-long-password")
        self.staff.save()
        for e in AuditLog.objects.filter(entity="users"):
            self.assertNotIn("password", e.after or {})

    def test_append_only_in_the_app(self):
        e = AuditLog.objects.first()
        e.action = "x"
        with self.assertRaises(AppendOnlyError):
            e.save()
        with self.assertRaises(AppendOnlyError):
            e.delete()
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.all().delete()
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.update(action="x")

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger")
    def test_append_only_in_the_database(self):
        for sql in ("update audit_log set action = 'x'", "delete from audit_log", "truncate audit_log"):
            with self.subTest(sql=sql), self.assertRaises(DatabaseError):
                with transaction.atomic(), connection.cursor() as cur:
                    cur.execute(sql)

    def test_staff_cannot_read_the_audit_log(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("audit")).status_code, 403)


class TaskEndpointTests(TestCase):
    @override_settings(CRON_SECRET="c" * 20, PROTRACK_ACCOUNT="", PROTRACK_PASSWORD="")
    def test_requires_secret(self):
        url = reverse("run_task", args=["poll-gps"])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.post(url, HTTP_X_CRON_SECRET="wrong").status_code, 403)
        res = self.client.post(url, HTTP_X_CRON_SECRET="c" * 20)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["result"]["note"], "Protrack not configured")
        self.assertEqual(self.client.post(reverse("run_task", args=["nope"]), HTTP_X_CRON_SECRET="c" * 20).status_code, 404)

    @override_settings(CRON_SECRET="")
    def test_disabled_without_secret(self):
        self.assertEqual(self.client.post(reverse("run_task", args=["poll-gps"]), HTTP_X_CRON_SECRET="").status_code, 403)
