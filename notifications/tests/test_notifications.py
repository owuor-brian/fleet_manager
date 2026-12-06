"""SMS (Africa's Talking) and Web Push, always mocked: nothing is ever sent."""
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.testing import NAIROBI_BOX, OUTSIDE, make_client, make_hire, make_owner, make_staff, make_vehicle
from notifications import senders
from notifications.models import Notification, PushSubscription
from notifications.queue import process_notifications
from tracking.ingest import PositionRecord, ingest_position
from tracking.services import set_geofence

AT = {"AT_USERNAME": "sandbox", "AT_API_KEY": "key", "AT_SENDER_ID": "FLEET"}
VAPID = {"VAPID_PUBLIC_KEY": "pub", "VAPID_PRIVATE_KEY": "priv", "VAPID_SUBJECT": "mailto:owner@example.invalid"}


def at_response(status="Success", message_id="ATXid_1"):
    res = mock.Mock(status_code=201)
    res.json.return_value = {"SMSMessageData": {"Recipients": [{"status": status, "messageId": message_id}]}}
    return res


class BreachFixture(TestCase):
    def setUp(self):
        self.owner = make_owner(phone="+254711000001")
        self.staff = make_staff()
        self.client_rec = make_client(self.staff, phone="+254722000002")
        self.vehicle = make_vehicle(self.owner, device="IMEI-9")
        make_hire(self.staff, self.vehicle, self.client_rec)
        set_geofence(self.owner, "Nairobi", NAIROBI_BOX)

    def open_breach(self):
        t0 = timezone.now() - timedelta(minutes=10)
        ingest_position(PositionRecord("protrack", "IMEI-9", *OUTSIDE, t0))
        self.assertEqual(ingest_position(PositionRecord("protrack", "IMEI-9", *OUTSIDE, t0 + timedelta(seconds=70))), "breach_opened")


class SmsTests(BreachFixture):
    @override_settings(**AT)
    def test_sms_sent_and_recorded(self):
        self.open_breach()
        with mock.patch("notifications.senders.requests.post", return_value=at_response()) as post:
            result = process_notifications()
        self.assertEqual(result, {"sent": 2, "failed": 0, "retry": 0})
        self.assertEqual(post.call_count, 2)
        url = post.call_args.args[0]
        self.assertIn("sandbox.africastalking.com", url)
        self.assertEqual(post.call_args.kwargs["headers"]["apiKey"], "key")
        self.assertEqual(post.call_args.kwargs["data"]["from"], "FLEET")
        self.assertTrue(all(n.status == "sent" and n.provider_message_id == "ATXid_1" for n in Notification.objects.all()))

    @override_settings(AT_USERNAME="", AT_API_KEY="")
    def test_not_configured_fails_safely(self):
        self.open_breach()
        with mock.patch("notifications.senders.requests.post") as post:
            result = process_notifications()
        post.assert_not_called()
        self.assertEqual(result["failed"], 2)
        self.assertIn("not configured", Notification.objects.first().last_error)

    @override_settings(**AT)
    def test_temporary_failure_is_retried_then_fails(self):
        self.open_breach()
        with mock.patch("notifications.senders.requests.post", return_value=at_response(status="InsufficientBalance")):
            self.assertEqual(process_notifications()["retry"], 2)
            process_notifications()
            result = process_notifications()
        self.assertEqual(result["failed"], 2)
        self.assertTrue(all(n.attempts == 3 for n in Notification.objects.all()))

    @override_settings(**AT)
    def test_invalid_number_is_permanent(self):
        self.open_breach()
        with mock.patch("notifications.senders.requests.post", return_value=at_response(status="InvalidPhoneNumber")):
            self.assertEqual(process_notifications()["failed"], 2)

    @override_settings(**AT, AT_DLR_SECRET="d" * 20)
    def test_delivery_report(self):
        self.open_breach()
        with mock.patch("notifications.senders.requests.post", return_value=at_response(message_id="M1")):
            process_notifications()
        url = reverse("delivery_report")
        self.assertEqual(self.client.post(url + "?secret=wrong", {"id": "M1", "status": "Success"}).status_code, 403)
        res = self.client.post(url + "?secret=" + "d" * 20, {"id": "M1", "status": "Success"})
        self.assertEqual(res.json()["updated"], 2)
        self.assertEqual(set(Notification.objects.values_list("status", flat=True)), {"delivered"})

    def test_sample_vehicles_never_message_anyone(self):
        self.vehicle.is_demo = True
        self.vehicle.save()
        self.open_breach()
        with self.settings(**AT), mock.patch("notifications.senders.requests.post") as post:
            process_notifications()
        post.assert_not_called()
        self.assertTrue(all("Demo data" in n.last_error for n in Notification.objects.all()))


class PushTests(BreachFixture):
    def setUp(self):
        super().setUp()
        self.sub = PushSubscription.objects.create(
            user=self.owner, endpoint="https://push.example/abc", p256dh="k", auth="a"
        )

    @override_settings(**VAPID, **AT)
    def test_owner_with_device_gets_push_not_sms(self):
        self.open_breach()
        owner_rows = Notification.objects.filter(kind="breach_owner")
        self.assertEqual(list(owner_rows.values_list("channel", flat=True)), ["push"])
        with mock.patch("pywebpush.webpush") as wp, mock.patch(
            "notifications.senders.requests.post", return_value=at_response()
        ):
            result = process_notifications()
        self.assertEqual(result["sent"], 2)
        payload = json.loads(wp.call_args.kwargs["data"])
        self.assertEqual(payload["title"], "Geofence alert")
        self.assertEqual(wp.call_args.kwargs["vapid_private_key"], "priv")

    @override_settings(**VAPID, **AT)
    def test_expired_subscription_is_removed_and_falls_back_to_sms(self):
        from pywebpush import WebPushException

        self.open_breach()
        gone = WebPushException("gone", response=mock.Mock(status_code=410))
        with mock.patch("pywebpush.webpush", side_effect=gone), mock.patch(
            "notifications.senders.requests.post", return_value=at_response()
        ):
            process_notifications()
        self.assertFalse(PushSubscription.objects.exists())
        sms = Notification.objects.get(kind="breach_owner", channel="sms")
        self.assertEqual((sms.recipient, sms.status), ("+254711000001", "sent"))

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="", VAPID_SUBJECT="", **AT)
    def test_push_not_configured_falls_back_to_sms(self):
        self.open_breach()
        with mock.patch("notifications.senders.requests.post", return_value=at_response()):
            process_notifications()
        push = Notification.objects.get(channel="push")
        self.assertEqual(push.status, "failed")
        self.assertTrue(Notification.objects.filter(kind="breach_owner", channel="sms", status="sent").exists())


class SubscriptionEndpointTests(TestCase):
    def test_owner_only_and_own_subscriptions(self):
        owner, other_owner, staff = make_owner(), make_owner(), make_staff()
        body = {"endpoint": "https://push.example/1", "keys": {"p256dh": "k", "auth": "a"}}
        url = reverse("push_subscribe")
        self.client.force_login(staff)
        self.assertEqual(self.client.post(url, json.dumps(body), content_type="application/json").status_code, 403)
        self.client.force_login(owner)
        self.assertEqual(self.client.post(url, "nope", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(url, json.dumps(body), content_type="application/json").status_code, 200)
        self.assertEqual(PushSubscription.objects.get().user, owner)
        # Another user cannot remove it.
        self.client.force_login(other_owner)
        self.client.post(reverse("push_unsubscribe"), json.dumps({"endpoint": body["endpoint"]}), content_type="application/json")
        self.assertTrue(PushSubscription.objects.exists())
        self.client.force_login(owner)
        self.client.post(reverse("push_unsubscribe"), json.dumps({"endpoint": body["endpoint"]}), content_type="application/json")
        self.assertFalse(PushSubscription.objects.exists())

    def test_csrf_is_enforced(self):
        from django.test import Client

        owner = make_owner()
        c = Client(enforce_csrf_checks=True)
        c.force_login(owner)
        body = {"endpoint": "https://push.example/1", "keys": {"p256dh": "k", "auth": "a"}}
        self.assertEqual(c.post(reverse("push_subscribe"), json.dumps(body), content_type="application/json").status_code, 403)


class SenderUnitTests(TestCase):
    @override_settings(AT_USERNAME="live-user", AT_API_KEY="k", AT_SENDER_ID="")
    def test_live_endpoint_and_no_sender_id(self):
        with mock.patch("notifications.senders.requests.post", return_value=at_response()) as post:
            self.assertEqual(senders.send_sms("+254700000001", "hi"), "ATXid_1")
        self.assertIn("https://api.africastalking.com", post.call_args.args[0])
        self.assertNotIn("from", post.call_args.kwargs["data"])
