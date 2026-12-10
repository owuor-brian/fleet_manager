"""Counts failed sign-ins for rate limiting; a successful one clears its account's count."""
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from accounts import throttle
from core.net import client_ip


@receiver(user_login_failed)
def _count_failure(sender, credentials, request=None, **kwargs):
    if request is None:
        return
    throttle.record_login_failure(str(credentials.get("username") or ""), client_ip(request))


@receiver(user_logged_in)
def _clear_on_success(sender, request, user, **kwargs):
    throttle.clear(throttle.LOGIN_PER_ACCOUNT, user.email)
