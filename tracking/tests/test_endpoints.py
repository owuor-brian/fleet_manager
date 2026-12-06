"""GPS webhook security and payload handling, Protrack polling, gps-go placeholder."""
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.testing import INSIDE, make_owner, make_staff, make_vehicle
from tracking.adapters import protrack
from tracking.adapters.webhook import sign
from tracking.models import IntegrationState, Position

SECRET = "x" * 32


@override_settings(GPS_WEBHOOK_SECRET=SECRET, GPS_WEBHOOK_ALLOWED_IPS=[])
class WebhookTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        make_vehicle(self.owner, device="SIM-001")
        self.url = reverse("gps_webhook")

    def body(self, **over):
        p = {
            "provider": "protrack",
            "device_id": "SIM-001",
            "lat": INSIDE[0],
            "lon": INSIDE[1],
            "recorded_at": (timezone.now() - timedelta(seconds=5)).isoformat(),
            "speed_kph": 40,
            "ignition": True,
        }
        p.update(over)
        return json.dumps({"positions": [p]}).encode()

    def post(self, body, signature=None):
        headers = {"HTTP_X_SIGNATURE": signature} if signature is not None else {}
        return self.client.post(self.url, data=body, content_type="application/json", **headers)

    def test_valid_signed_call_is_ingested(self):
        body = self.body()
        res = self.post(body, sign(body, SECRET))
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["outcomes"], {"stored_no_geofence": 1})
        self.assertEqual(Position.objects.count(), 1)

    def test_unsigned_and_wrongly_signed_calls_are_rejected(self):
        body = self.body()
        self.assertEqual(self.post(body).status_code, 401)
        self.assertEqual(self.post(body, "0" * 64).status_code, 401)
        self.assertEqual(self.post(body, sign(body, "y" * 32)).status_code, 401)
        self.assertEqual(Position.objects.count(), 0)

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_invalid_payloads(self):
        bad = [
            b"not json",
            json.dumps({"nope": []}).encode(),
            self.body(provider="other"),
            self.body(lat="1.0"),
            self.body(recorded_at="yesterday"),
            self.body(recorded_at="2026-12-01T10:00:00"),  # no time zone
            json.dumps({"positions": [{}] * 501}).encode(),
        ]
        for body in bad:
            with self.subTest(body=body[:60]):
                self.assertEqual(self.post(body, sign(body, SECRET)).status_code, 400)
        self.assertEqual(Position.objects.count(), 0)

    def test_out_of_range_point_is_reported_not_stored(self):
        body = self.body(lat=0, lon=0)
        res = self.post(body, sign(body, SECRET))
        self.assertEqual(res.json()["outcomes"], {"invalid_position": 1})

    @override_settings(GPS_WEBHOOK_SECRET="")
    def test_not_configured(self):
        body = self.body()
        self.assertEqual(self.post(body, sign(body, "")).status_code, 503)

    @override_settings(GPS_WEBHOOK_ALLOWED_IPS=["10.0.0.1"])
    def test_ip_allow_list(self):
        body = self.body()
        self.assertEqual(self.post(body, sign(body, SECRET)).status_code, 403)


class GpsGoPlaceholderTests(TestCase):
    @override_settings(GPSGO_WEBHOOK_TOKEN="t" * 32)
    def test_token_then_not_implemented(self):
        self.assertEqual(self.client.post("/gps/gpsgo/wrong-token-wrong-token-wrong/").status_code, 403)
        res = self.client.post("/gps/gpsgo/" + "t" * 32 + "/")
        self.assertEqual(res.status_code, 501)

    @override_settings(GPSGO_WEBHOOK_TOKEN="")
    def test_disabled_without_token(self):
        self.assertEqual(self.client.post("/gps/gpsgo/anything-at-all-here-xxxxxx/").status_code, 403)


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, track_records):
        self.calls = []
        self.track_records = track_records

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params))
        if url.endswith("/api/authorization"):
            return FakeResponse({"code": 0, "record": {"access_token": "tok", "expires_in": 7200}})
        return FakeResponse({"code": 0, "record": self.track_records})


class ProtrackTests(TestCase):
    def test_signature_matches_documented_formula(self):
        import hashlib

        md5 = lambda s: hashlib.md5(s.encode()).hexdigest()  # noqa: E731
        self.assertEqual(protrack.signature("pw", 1700000000), md5(md5("pw") + "1700000000"))

    def test_parse_track_record(self):
        now_s = int(timezone.now().timestamp())
        p = protrack.parse_track_record(
            {"imei": "123", "gpstime": now_s, "latitude": "-1.29", "longitude": "36.82", "speed": "40", "accstatus": 1}
        )
        self.assertEqual((p.device_id, p.lat, p.lon, p.ignition), ("123", -1.29, 36.82, True))
        self.assertIsNone(protrack.parse_track_record({"imei": "1", "datastatus": 1, "gpstime": now_s}))
        self.assertIsNone(protrack.parse_track_record({"imei": "1", "gpstime": now_s, "latitude": 0, "longitude": 0}))
        ms = protrack.parse_track_record({"imei": "1", "gpstime": now_s * 1000, "latitude": 1, "longitude": 1})
        self.assertEqual(int(ms.recorded_at.timestamp()), now_s)

    @override_settings(PROTRACK_ACCOUNT="", PROTRACK_PASSWORD="")
    def test_poll_without_configuration_does_nothing(self):
        self.assertEqual(protrack.poll(session=FakeSession([])), ([], "Protrack not configured"))

    @override_settings(PROTRACK_ACCOUNT="acct", PROTRACK_PASSWORD="pw", PROTRACK_BASE_URL="https://api.example")
    def test_poll_logs_in_caches_token_and_fetches(self):
        owner = make_owner()
        make_vehicle(owner, device="111")
        now_s = int(timezone.now().timestamp())
        session = FakeSession([{"imei": "111", "gpstime": now_s, "latitude": -1.29, "longitude": 36.82}])
        positions, note = protrack.poll(session=session)
        self.assertIsNone(note)
        self.assertEqual([p.device_id for p in positions], ["111"])
        self.assertEqual(IntegrationState.objects.get(key=protrack.TOKEN_KEY).value["access_token"], "tok")
        protrack.poll(session=session)
        logins = [c for c in session.calls if c[0].endswith("/api/authorization")]
        self.assertEqual(len(logins), 1)  # the cached token was reused

    def test_poll_task_ingests(self):
        from core.tasks import poll_gps

        with mock.patch("tracking.adapters.protrack.poll", return_value=([], "Protrack not configured")):
            self.assertEqual(poll_gps()["note"], "Protrack not configured")


class LiveDataPrivacyTests(TestCase):
    def test_staff_cannot_reach_location_data(self):
        staff = make_staff()
        self.client.force_login(staff)
        for name in ("map", "map_live", "geofence", "alerts"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_owner_live_json(self):
        owner = make_owner()
        make_vehicle(owner, device="D1")
        self.client.force_login(owner)
        res = self.client.get(reverse("map_live"))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["vehicles"]), 1)
        self.assertIn("no-store", res["Cache-Control"])
