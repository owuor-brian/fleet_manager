"""Rate limits for sign-in and password reset, kept in the database so every
web process shares them. Identifiers are stored only as SHA-256 hashes."""
import hashlib
import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limit:
    scope: str
    max_hits: int
    window: timedelta


# Failed sign-ins for one email address, and from one IP address.
LOGIN_PER_ACCOUNT = Limit("login-account", 10, timedelta(minutes=15))
LOGIN_PER_IP = Limit("login-ip", 30, timedelta(minutes=15))
# Password-reset emails asked for, per IP address and per email address.
RESET_PER_IP = Limit("reset-ip", 5, timedelta(hours=1))
RESET_PER_EMAIL = Limit("reset-email", 3, timedelta(hours=1))

LOCKED_MESSAGE = "Too many failed sign-in attempts. Wait 15 minutes and try again."


def _key(limit: Limit, ident: str) -> str:
    return hashlib.sha256(f"{limit.scope}:{ident.strip().lower()}".encode()).hexdigest()


def hits(limit: Limit, ident: str) -> int:
    from accounts.models import Throttle

    if not ident:
        return 0
    row = Throttle.objects.filter(key=_key(limit, ident)).first()
    if row is None or timezone.now() - row.window_start >= limit.window:
        return 0
    return row.hits


def is_over(limit: Limit, ident: str) -> bool:
    return hits(limit, ident) >= limit.max_hits


def hit(limit: Limit, ident: str) -> int:
    """Count one event and return the count in the current window."""
    from accounts.models import Throttle

    if not ident:
        return 0
    now = timezone.now()
    with transaction.atomic():
        row, created = Throttle.objects.select_for_update().get_or_create(
            key=_key(limit, ident), defaults={"hits": 1, "window_start": now}
        )
        if not created:
            if now - row.window_start >= limit.window:
                row.hits, row.window_start = 1, now
            else:
                row.hits += 1
            row.save(update_fields=["hits", "window_start"])
        # Old windows are of no further use.
        Throttle.objects.filter(window_start__lt=now - timedelta(days=1)).delete()
    return row.hits


def clear(limit: Limit, ident: str) -> None:
    from accounts.models import Throttle

    if ident:
        Throttle.objects.filter(key=_key(limit, ident)).delete()


def login_locked(email: str, ip: str) -> bool:
    return is_over(LOGIN_PER_ACCOUNT, email) or is_over(LOGIN_PER_IP, ip)


def record_login_failure(email: str, ip: str) -> None:
    if hit(LOGIN_PER_ACCOUNT, email) == LOGIN_PER_ACCOUNT.max_hits:
        log.warning("Sign-in locked for an account after %s failures", LOGIN_PER_ACCOUNT.max_hits)
    if hit(LOGIN_PER_IP, ip) == LOGIN_PER_IP.max_hits:
        log.warning("Sign-in locked for IP %s after %s failures", ip, LOGIN_PER_IP.max_hits)
