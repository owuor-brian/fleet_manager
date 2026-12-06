"""Outgoing channels: Africa's Talking SMS and Web Push.

Both read their credentials from server-side settings only. When a channel is
not configured, sending raises PermanentError("... is not configured") and
the message is marked failed; nothing is sent and nothing crashes.
"""
from __future__ import annotations

import json
import re

import requests
from django.conf import settings


class PermanentError(Exception):
    """Retrying will not help (not configured, invalid number, expired subscription)."""


class SubscriptionGone(PermanentError):
    pass


def sms_configured() -> bool:
    return bool(settings.AT_USERNAME and settings.AT_API_KEY)


def push_configured() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY and settings.VAPID_SUBJECT)


def send_sms(to: str, message: str) -> str:
    """Send one SMS through Africa's Talking. Returns the provider message id."""
    if not sms_configured():
        raise PermanentError("SMS is not configured (AT_USERNAME, AT_API_KEY)")
    username = settings.AT_USERNAME
    base = "https://api.sandbox.africastalking.com" if username == "sandbox" else "https://api.africastalking.com"
    form = {"username": username, "to": to, "message": message}
    if settings.AT_SENDER_ID:
        form["from"] = settings.AT_SENDER_ID
    res = requests.post(
        f"{base}/version1/messaging",
        data=form,
        headers={"apiKey": settings.AT_API_KEY, "Accept": "application/json"},
        timeout=20,
    )
    if res.status_code >= 400:
        raise RuntimeError(f"Africa's Talking HTTP {res.status_code}: {res.text[:200]}")
    data = res.json()
    recipients = ((data or {}).get("SMSMessageData") or {}).get("Recipients") or []
    first = recipients[0] if recipients else None
    if not first or first.get("status") != "Success":
        reason = (first or {}).get("status") or ((data or {}).get("SMSMessageData") or {}).get("Message") or "unknown"
        if re.search(r"Invalid|Blacklist|Rejected", str(reason), re.IGNORECASE):
            raise PermanentError(f"SMS rejected: {reason}")
        raise RuntimeError(f"SMS failed: {reason}")
    return str(first.get("messageId"))


def send_push(subscription, title: str, body: str, url: str = "/", tag: str | None = None) -> None:
    """Send one Web Push message. Raises SubscriptionGone when the browser dropped it."""
    if not push_configured():
        raise PermanentError("Web push is not configured (VAPID keys)")
    try:
        from pywebpush import WebPushException, webpush
    except ImportError as exc:  # pragma: no cover - dependency is in requirements.txt
        raise PermanentError("Web push library is not installed (pywebpush)") from exc
    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=json.dumps({"title": title, "body": body, "url": url, "tag": tag}),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=3600,
            headers={"Urgency": "high"},
            timeout=20,
        )
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):
            raise SubscriptionGone("Push subscription expired") from exc
        raise RuntimeError(f"Push failed: {exc}") from exc
