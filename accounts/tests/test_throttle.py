"""Sign-in and password-reset rate limits (accounts/throttle.py)."""
from datetime import timedelta

from django.core import mail
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import throttle
from accounts.models import Throttle
from core.net import client_ip
from core.testing import make_owner, make_staff

GOOD = "correct-horse-battery-staple"


class LoginLockoutTests(TestCase):
    def setUp(self):
        self.staff = make_staff()

    def _login(self, password, email=None, ip="10.0.0.1"):
        return self.client.post(
            reverse("login"), {"username": email or self.staff.email, "password": password}, REMOTE_ADDR=ip
        )

    def test_account_locks_after_repeated_failures_even_with_right_password(self):
        for _ in range(throttle.LOGIN_PER_ACCOUNT.max_hits):
            self.assertContains(self._login("wrong"), "Wrong email or password.")
        res = self._login(GOOD)
        self.assertContains(res, "Too many failed sign-in attempts")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_lock_applies_whatever_the_case_of_the_email(self):
        for _ in range(throttle.LOGIN_PER_ACCOUNT.max_hits):
            self._login("wrong", email=self.staff.email.upper())
        self.assertContains(self._login(GOOD), "Too many failed sign-in attempts")

    def test_lock_expires_after_the_window(self):
        for _ in range(throttle.LOGIN_PER_ACCOUNT.max_hits):
            self._login("wrong")
        Throttle.objects.update(window_start=timezone.now() - throttle.LOGIN_PER_ACCOUNT.window - timedelta(seconds=1))
        self.assertRedirects(self._login(GOOD), reverse("dashboard"))

    def test_success_clears_the_account_count(self):
        for _ in range(throttle.LOGIN_PER_ACCOUNT.max_hits - 1):
            self._login("wrong")
        self.assertRedirects(self._login(GOOD), reverse("dashboard"))
        self.client.logout()
        self._login("wrong")
        self.assertRedirects(self._login(GOOD), reverse("dashboard"))

    def test_one_ip_trying_many_accounts_is_locked(self):
        for i in range(throttle.LOGIN_PER_IP.max_hits):
            self._login("wrong", email=f"nobody{i}@test.invalid")
        self.assertContains(self._login(GOOD), "Too many failed sign-in attempts")
        # Another address can still sign in.
        self.assertRedirects(self._login(GOOD, ip="10.0.0.2"), reverse("dashboard"))

    def test_no_email_or_ip_is_stored_in_clear(self):
        self._login("wrong")
        keys = list(Throttle.objects.values_list("key", flat=True))
        self.assertEqual(len(keys), 2)
        for key in keys:
            self.assertNotIn("@", key)
            self.assertNotIn("10.0.0.1", key)

    def test_admin_sign_in_is_locked_too(self):
        owner = make_owner()
        url = reverse("admin:login")
        for _ in range(throttle.LOGIN_PER_ACCOUNT.max_hits):
            self.client.post(url, {"username": owner.email, "password": "wrong"}, REMOTE_ADDR="10.0.0.9")
        res = self.client.post(url, {"username": owner.email, "password": GOOD}, REMOTE_ADDR="10.0.0.9")
        self.assertContains(res, "Too many failed sign-in attempts")
        self.assertNotIn("_auth_user_id", self.client.session)


class PasswordResetLimitTests(TestCase):
    def test_reset_emails_are_capped_per_address_and_page_looks_the_same(self):
        staff = make_staff()
        for _ in range(throttle.RESET_PER_EMAIL.max_hits + 2):
            res = self.client.post(reverse("password_reset"), {"email": staff.email}, REMOTE_ADDR="10.1.0.1")
            self.assertRedirects(res, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), throttle.RESET_PER_EMAIL.max_hits)

    def test_reset_emails_are_capped_per_ip(self):
        people = [make_staff() for _ in range(throttle.RESET_PER_IP.max_hits + 2)]
        for p in people:
            self.client.post(reverse("password_reset"), {"email": p.email}, REMOTE_ADDR="10.1.0.2")
        self.assertEqual(len(mail.outbox), throttle.RESET_PER_IP.max_hits)


class ClientIpTests(TestCase):
    def _req(self, xff=None):
        extra = {"REMOTE_ADDR": "10.9.9.9"}
        if xff is not None:
            extra["HTTP_X_FORWARDED_FOR"] = xff
        return RequestFactory().get("/", **extra)

    def test_forwarded_header_is_ignored_without_trusted_proxies(self):
        self.assertEqual(client_ip(self._req("1.2.3.4")), "10.9.9.9")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_only_the_proxy_written_entry_is_trusted(self):
        # The client wrote "6.6.6.6"; the proxy appended the real address.
        self.assertEqual(client_ip(self._req("6.6.6.6, 1.2.3.4")), "1.2.3.4")

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_short_header_falls_back_to_the_connection(self):
        self.assertEqual(client_ip(self._req("1.2.3.4")), "10.9.9.9")
