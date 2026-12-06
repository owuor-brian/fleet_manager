"""Queue and send breach alerts (FR-F4, FR-N1 to FR-N3).

queue_breach_notifications() is called inside the ingest transaction when a
breach opens. process_notifications() sends whatever is pending; it is run
straight after ingest and by the worker every minute for retries.
"""
from __future__ import annotations

import logging
import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import Role, User
from core.models import AppSettings, MessageTemplate
from notifications import senders
from notifications.models import Channel, Notification, NotificationKind, NotificationStatus, PushSubscription

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


class DemoDataBlocked(senders.PermanentError):
    pass


def render_template(key: str, variables: dict[str, str]) -> str:
    text = MessageTemplate.body_for(key)
    for name, value in variables.items():
        text = text.replace("{{" + name + "}}", value or "")
    return re.sub(r"\{\{[a-z_]+\}\}", "", text)


def _queue(breach, kind: str, channel: str, recipient: str, body: str) -> bool:
    if Notification.objects.filter(breach=breach, kind=kind, channel=channel, recipient=recipient).exists():
        return False
    try:
        with transaction.atomic():
            Notification.objects.create(breach=breach, kind=kind, channel=channel, recipient=recipient, body=body)
        return True
    except IntegrityError:
        return False


def queue_breach_notifications(breach) -> int:
    """One owner alert per owner device or phone, one client warning."""
    vehicle = breach.vehicle
    client = breach.hire.client if breach.hire_id else None
    variables = {
        "plate": vehicle.plate,
        "time": timezone.localtime(breach.opened_at).strftime("%d %b %H:%M"),
        "client_name": client.full_name if client else "none (vehicle not on hire)",
        "client_phone": client.phone if client else "",
        "company_name": AppSettings.load().company_name,
    }
    owner_body = render_template("breach_owner", variables)
    queued = 0
    owners = User.objects.filter(role=Role.OWNER, is_active=True)
    for owner in owners:
        subs = list(PushSubscription.objects.filter(user=owner))
        for sub in subs:
            queued += _queue(breach, NotificationKind.BREACH_OWNER, Channel.PUSH, str(sub.id), owner_body)
        # Owners with no push device get SMS straight away (FR-N1 fallback).
        if not subs and owner.phone:
            queued += _queue(breach, NotificationKind.BREACH_OWNER, Channel.SMS, owner.phone, owner_body)
    if client and client.phone:
        queued += _queue(
            breach,
            NotificationKind.BREACH_CLIENT,
            Channel.SMS,
            client.phone,
            render_template("breach_client", variables),
        )
    return queued


def _claim(notification_id):
    with transaction.atomic():
        n = (
            Notification.objects.select_for_update(skip_locked=True)
            .filter(pk=notification_id, status=NotificationStatus.PENDING)
            .first()
        )
        if n is None:
            return None
        n.status = NotificationStatus.SENDING
        n.attempts += 1
        n.save()
        return n


def _fallback_to_sms(n: Notification, user_id) -> None:
    """An owner's push failed for good: send the same alert by SMS instead."""
    owners = User.objects.filter(role=Role.OWNER, is_active=True, phone__isnull=False)
    if user_id:
        owners = owners.filter(pk=user_id)
    for owner in owners:
        _queue(n.breach, n.kind, Channel.SMS, owner.phone, n.body)


def _send(n: Notification):
    """Returns (provider_message_id, push_user_id)."""
    if n.breach_id and n.breach.vehicle.is_demo:
        # Sample data must never reach a real phone or device.
        raise DemoDataBlocked("Demo data: message not sent")
    if n.channel == Channel.SMS:
        return senders.send_sms(n.recipient, n.body), None
    sub = PushSubscription.objects.filter(pk=n.recipient).first()
    if sub is None:
        raise senders.PermanentError("Push subscription no longer exists")
    try:
        senders.send_push(sub, "Geofence alert", n.body, url="/map/", tag=str(n.breach_id) if n.breach_id else None)
    except senders.SubscriptionGone as exc:
        user_id = sub.user_id
        sub.delete()
        exc.user_id = user_id
        raise
    except Exception as exc:
        exc.user_id = sub.user_id
        raise
    return None, sub.user_id


def process_notifications(limit: int = 50, _follow_up: bool = False) -> dict[str, int]:
    result = {"sent": 0, "failed": 0, "retry": 0}
    pending = list(
        Notification.objects.filter(status=NotificationStatus.PENDING).order_by("created_at").values_list("id", flat=True)[:limit]
    )
    for nid in pending:
        n = _claim(nid)
        if n is None:
            continue
        try:
            provider_id, _ = _send(n)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded on the row
            final = isinstance(exc, senders.PermanentError) or n.attempts >= MAX_ATTEMPTS
            n.status = NotificationStatus.FAILED if final else NotificationStatus.PENDING
            n.last_error = str(exc)[:500]
            n.save()
            if final:
                result["failed"] += 1
                if (
                    n.channel == Channel.PUSH
                    and n.kind == NotificationKind.BREACH_OWNER
                    and not isinstance(exc, DemoDataBlocked)
                ):
                    _fallback_to_sms(n, getattr(exc, "user_id", None))
            else:
                result["retry"] += 1
            log.warning("Notification %s failed: %s", n.id, exc)
            continue
        n.status = NotificationStatus.SENT
        n.sent_at = timezone.now()
        n.provider_message_id = provider_id
        n.last_error = ""
        n.save()
        result["sent"] += 1
    # Fallback SMS rows created above go out on this same run.
    if result["failed"] and not _follow_up:
        again = process_notifications(limit=20, _follow_up=True)
        for k in result:
            result[k] += again[k]
    return result


def apply_delivery_report(provider_message_id: str, status: str, failure_reason: str = "") -> int:
    """Africa's Talking delivery report: mark the message delivered or failed."""
    mapped = (
        NotificationStatus.DELIVERED
        if status == "Success"
        else NotificationStatus.FAILED
        if status in ("Failed", "Rejected")
        else None
    )
    if not mapped or not provider_message_id:
        return 0
    count = 0
    for n in Notification.objects.filter(provider_message_id=provider_message_id):
        n.status = mapped
        n.last_error = f"Delivery report: {failure_reason or status}" if mapped == NotificationStatus.FAILED else ""
        n.save()
        count += 1
    return count
