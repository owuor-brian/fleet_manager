import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class NotificationKind(models.TextChoices):
    BREACH_OWNER = "breach_owner", "Owner alert"
    BREACH_CLIENT = "breach_client", "Client warning"


class Channel(models.TextChoices):
    PUSH = "push", "Push"
    SMS = "sms", "SMS"


class NotificationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SENDING = "sending", "Sending"
    SENT = "sent", "Sent"
    DELIVERED = "delivered", "Delivered"
    FAILED = "failed", "Failed"


class Notification(models.Model):
    """One outgoing message and its delivery status (FR-N1 to FR-N3).

    The unique key means a breach alerts each recipient once on each channel,
    however many times the queueing code runs (FR-F4).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    breach = models.ForeignKey(
        "tracking.Breach", on_delete=models.PROTECT, null=True, blank=True, related_name="notifications"
    )
    kind = models.CharField(max_length=20, choices=NotificationKind.choices)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    recipient = models.CharField(max_length=200, help_text="Phone number for SMS, subscription id for push")
    body = models.TextField()
    status = models.CharField(max_length=10, choices=NotificationStatus.choices, default=NotificationStatus.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True, default="")
    provider_message_id = models.CharField(max_length=100, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notifications"
        ordering = ["created_at"]
        indexes = [
            models.Index(
                fields=["status"], condition=Q(status__in=["pending", "sending"]), name="notifications_queue_idx"
            ),
            models.Index(fields=["provider_message_id"], name="notifications_provider_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["breach", "kind", "channel", "recipient"], name="notifications_once_per_recipient"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=[c.value for c in NotificationKind]), name="notifications_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(channel__in=[c.value for c in Channel]), name="notifications_channel_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=[c.value for c in NotificationStatus]), name="notifications_status_valid"
            ),
        ]

    @property
    def label(self) -> str:
        who = "Client" if self.kind == NotificationKind.BREACH_CLIENT else "Owner"
        return f"{who} {'SMS' if self.channel == Channel.SMS else 'push'}: {self.status}"


class PushSubscription(models.Model):
    """A browser that asked for owner alerts. Each user manages their own."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "push_subscriptions"
