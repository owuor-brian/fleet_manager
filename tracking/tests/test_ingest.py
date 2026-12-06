"""GPS ingest, geofence breaches, alert de-duplication and the red badge."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from core.models import AuditLog
from core.testing import INSIDE, NAIROBI_BOX, OUTSIDE, make_client, make_hire, make_owner, make_staff, make_vehicle
from notifications.models import Notification
from tracking import services
from tracking.ingest import PositionRecord, ingest_position
from tracking.models import Breach, Position, VehicleGeoState


class IngestTests(TestCase):
    def setUp(self):
        self.owner = make_owner(phone="+254711000001")
        self.staff = make_staff()
        self.client_rec = make_client(self.staff, phone="+254722000002")
        self.vehicle = make_vehicle(self.owner, device="IMEI-1")
        self.hire = make_hire(self.staff, self.vehicle, self.client_rec, hours_ago=2)
        self.t0 = timezone.now() - timedelta(hours=1)

    def ingest(self, pos, s, device="IMEI-1", provider="protrack"):
        return ingest_position(PositionRecord(provider, device, pos[0], pos[1], self.t0 + timedelta(seconds=s)))

    def fence(self):
        services.set_geofence(self.owner, "Nairobi", NAIROBI_BOX)

    def live(self):
        return next(r for r in services.live_vehicles() if r["vehicle_id"] == str(self.vehicle.pk))

    def notifications(self):
        return list(
            Notification.objects.filter(breach__vehicle=self.vehicle)
            .order_by("kind")
            .values_list("kind", "channel", "recipient")
        )

    def test_invalid_payloads(self):
        self.assertEqual(self.ingest((0, 0), 0), "invalid_position")
        self.assertEqual(self.ingest((95, 36.8), 0), "invalid_position")
        self.assertEqual(self.ingest((-1.29, 200), 0), "invalid_position")
        future = PositionRecord("protrack", "IMEI-1", *INSIDE, timezone.now() + timedelta(hours=1))
        self.assertEqual(ingest_position(future), "invalid_time")
        self.assertEqual(self.ingest(INSIDE, 0, device="NOPE"), "unknown_device")
        self.assertEqual(self.ingest(INSIDE, 0, provider="gpsgo"), "unknown_device")
        self.assertEqual(Position.objects.count(), 0)

    def test_without_geofence_points_are_stored(self):
        self.assertEqual(self.ingest(INSIDE, 0), "stored_no_geofence")
        self.assertEqual(VehicleGeoState.objects.get(vehicle=self.vehicle).lat, INSIDE[0])

    def test_breach_lifecycle(self):
        self.fence()
        # Debounce: a short trip outside does not alert.
        self.assertEqual(self.ingest(INSIDE, 0), "inside")
        self.assertEqual(self.ingest(OUTSIDE, 10), "outside_pending")
        self.assertEqual(self.ingest(OUTSIDE, 40), "outside_pending")  # 2 points but only 30 s
        self.assertEqual(self.ingest(INSIDE, 50), "inside")
        self.assertEqual(self.notifications(), [])

        # A real exit opens one breach, one owner alert and one client warning.
        self.assertEqual(self.ingest(OUTSIDE, 100), "outside_pending")
        self.assertEqual(self.ingest(OUTSIDE, 170), "breach_opened")
        self.assertEqual(self.ingest(OUTSIDE, 200), "outside")
        self.assertEqual(self.ingest(OUTSIDE, 230), "outside")
        self.assertEqual(
            self.notifications(),
            [("breach_client", "sms", "+254722000002"), ("breach_owner", "sms", "+254711000001")],
        )
        self.assertEqual(Breach.objects.get(vehicle=self.vehicle).hire_id, self.hire.pk)
        live = self.live()
        self.assertIsNotNone(live["alert_breach_id"])
        self.assertEqual(live["geo_state"], "outside")

        # Duplicates and late points do not move the marker.
        self.assertEqual(self.ingest(OUTSIDE, 230), "duplicate")
        self.assertEqual(self.ingest(INSIDE, 220), "history_only")
        self.assertEqual(self.live()["geo_state"], "outside")

        # Back inside: the badge stays until the owner acknowledges.
        self.assertEqual(self.ingest(INSIDE, 300), "breach_closed")
        live = self.live()
        self.assertEqual(live["geo_state"], "inside")
        breach = Breach.objects.get(pk=live["alert_breach_id"])
        with self.assertRaises(PermissionDenied):
            services.acknowledge_breach(self.staff, breach, "")
        services.acknowledge_breach(self.owner, breach, "Client called, wrong turn")
        self.assertIsNone(self.live()["alert_breach_id"])

        # Acknowledged while still outside: the badge stays until back inside.
        self.ingest(OUTSIDE, 400)
        self.assertEqual(self.ingest(OUTSIDE, 470), "breach_opened")
        second = Breach.objects.get(pk=self.live()["alert_breach_id"])
        services.acknowledge_breach(self.owner, second)
        self.assertEqual(self.live()["alert_breach_id"], str(second.pk))
        self.ingest(INSIDE, 500)
        self.assertIsNone(self.live()["alert_breach_id"])
        # A second exit alerts again: 2 breaches x 2 messages.
        self.assertEqual(len(self.notifications()), 4)
        self.assertGreater(Position.objects.filter(vehicle=self.vehicle).count(), 5)

    def test_breach_alerts_are_queued_once_per_recipient(self):
        from notifications.queue import queue_breach_notifications

        self.fence()
        self.ingest(OUTSIDE, 0)
        self.assertEqual(self.ingest(OUTSIDE, 70), "breach_opened")
        breach = Breach.objects.get(vehicle=self.vehicle)
        self.assertEqual(queue_breach_notifications(breach), 0)
        self.assertEqual(queue_breach_notifications(breach), 0)
        self.assertEqual(Notification.objects.filter(breach=breach).count(), 2)

    def test_no_client_warning_when_not_on_hire(self):
        other = make_vehicle(self.owner, device="IMEI-2")
        self.fence()
        self.ingest(OUTSIDE, 0, device="IMEI-2")
        self.assertEqual(self.ingest(OUTSIDE, 70, device="IMEI-2"), "breach_opened")
        kinds = set(Notification.objects.filter(breach__vehicle=other).values_list("kind", flat=True))
        self.assertEqual(kinds, {"breach_owner"})

    def test_breaches_are_system_actions_in_the_audit_log(self):
        self.fence()
        self.ingest(OUTSIDE, 0)
        self.ingest(OUTSIDE, 70)
        entry = AuditLog.objects.filter(entity="breaches", action="insert").first()
        self.assertEqual(entry.actor_kind, "system")
        breach = Breach.objects.get(vehicle=self.vehicle)
        services.acknowledge_breach(self.owner, breach)
        ack = AuditLog.objects.filter(entity="breaches", action="update", actor_id=self.owner.pk).first()
        self.assertIsNotNone(ack)

    def test_stale_flag(self):
        self.ingest(INSIDE, 0)  # an hour ago, stale after 10 minutes by default
        self.assertTrue(self.live()["is_stale"])
        ingest_position(PositionRecord("protrack", "IMEI-1", *INSIDE, timezone.now()))
        self.assertFalse(self.live()["is_stale"])

    def test_purge_old_positions(self):
        old = PositionRecord("protrack", "IMEI-1", *INSIDE, timezone.now() - timedelta(days=100))
        ingest_position(old)
        self.ingest(INSIDE, 0)
        self.assertEqual(services.purge_old_positions(), 1)
        self.assertEqual(Position.objects.count(), 1)

    def test_geofence_owner_only_and_versioned(self):
        with self.assertRaises(PermissionDenied):
            services.set_geofence(self.staff, "x", NAIROBI_BOX)
        a = services.set_geofence(self.owner, "First", NAIROBI_BOX)
        b = services.set_geofence(self.owner, "Second", NAIROBI_BOX)
        a.refresh_from_db()
        self.assertFalse(a.active)
        self.assertTrue(b.active)
        entry = AuditLog.objects.filter(entity="geofences", action="insert").first()
        self.assertNotIn("geojson", entry.after)
