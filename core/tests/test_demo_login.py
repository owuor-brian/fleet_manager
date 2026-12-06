"""The no-password demo login must stay off unless every switch is on, and must
never sign in a real account."""
from django.test import TestCase, override_settings

from accounts.models import Role
from core.testing import make_owner, make_staff

ON = {"DEBUG": True, "ALLOW_DEMO_DATA": True, "DEMO_AUTO_LOGIN": "owner"}


class DemoLoginTests(TestCase):
    def setUp(self):
        self.real_owner = make_owner()
        self.demo_owner = make_owner(is_demo=True)
        self.demo_staff = make_staff(is_demo=True)

    def signed_in_as(self, url="/"):
        res = self.client.get(url)
        return res, self.client.session.get("_auth_user_id")

    def test_off_by_default(self):
        res, uid = self.signed_in_as()
        self.assertEqual(res.status_code, 302)
        self.assertIsNone(uid)

    def test_each_switch_is_required(self):
        for missing in ({"DEBUG": False}, {"ALLOW_DEMO_DATA": False}, {"DEMO_AUTO_LOGIN": ""}):
            with self.subTest(missing=missing), override_settings(**{**ON, **missing}):
                self.client.logout()
                res, uid = self.signed_in_as()
                self.assertIsNone(uid)

    @override_settings(**ON)
    def test_signs_in_sample_owner_and_switches_to_staff(self):
        res, uid = self.signed_in_as()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(uid, str(self.demo_owner.pk))
        self.assertContains(res, "Demo mode with sample data")
        res, uid = self.signed_in_as("/?demo_as=staff")
        self.assertEqual(uid, str(self.demo_staff.pk))

    @override_settings(**ON)
    def test_never_signs_in_a_real_account(self):
        self.demo_owner.delete()
        res, uid = self.signed_in_as()
        self.assertIsNone(uid)
        self.assertEqual(self.real_owner.role, Role.OWNER)
