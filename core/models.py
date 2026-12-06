from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MinLengthValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class AppendOnlyError(ValidationError):
    pass


class AppendOnlyQuerySet(models.QuerySet):
    """Rows can be added, never changed or removed (except a deliberate purge)."""

    def update(self, **kwargs):
        from core.audit import purge_allowed

        if not purge_allowed():
            raise AppendOnlyError(f"{self.model._meta.db_table} rows cannot be changed or deleted")
        return super().update(**kwargs)

    def delete(self):
        from core.audit import purge_allowed

        if not purge_allowed():
            raise AppendOnlyError(f"{self.model._meta.db_table} rows cannot be changed or deleted")
        return super().delete()


class AppendOnlyModel(models.Model):
    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        from core.audit import purge_allowed

        if not self._state.adding and not purge_allowed():
            raise AppendOnlyError(f"{self._meta.db_table} rows cannot be changed or deleted")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        from core.audit import purge_allowed

        if not purge_allowed():
            raise AppendOnlyError(f"{self._meta.db_table} rows cannot be changed or deleted")
        return super().delete(*args, **kwargs)


class AppSettings(models.Model):
    """Single row of business settings. Created on first use, not by migrations."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    company_name = models.CharField(max_length=100, default="Fleet")
    stale_after_minutes = models.PositiveIntegerField(default=10, validators=[MinValueValidator(1)])
    location_retention_days = models.PositiveIntegerField(default=90, validators=[MinValueValidator(7)])
    breach_min_points = models.PositiveIntegerField(default=2, validators=[MinValueValidator(1)])
    breach_min_seconds = models.PositiveIntegerField(default=60)
    return_grace_minutes = models.PositiveIntegerField(default=120)

    class Meta:
        db_table = "app_settings"
        verbose_name = "app settings"
        verbose_name_plural = "app settings"
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="app_settings_single_row"),
            models.CheckConstraint(condition=Q(stale_after_minutes__gt=0), name="app_settings_stale_positive"),
            models.CheckConstraint(condition=Q(location_retention_days__gte=7), name="app_settings_retention_min"),
            models.CheckConstraint(condition=Q(breach_min_points__gte=1), name="app_settings_breach_points_min"),
        ]

    def __str__(self):
        return "App settings"

    @classmethod
    def load(cls) -> "AppSettings":
        obj = cls.objects.filter(pk=1).first()
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
        return obj


DEFAULT_TEMPLATES = {
    "breach_owner": (
        "Owner alert when a vehicle leaves the city boundary",
        "ALERT: {{plate}} has left the Nairobi boundary at {{time}}. Client: {{client_name}} {{client_phone}}.",
    ),
    "breach_client": (
        "Automatic warning to the client when their vehicle leaves the city boundary",
        "Dear {{client_name}}, vehicle {{plate}} has left the permitted area. "
        "Please return within the Nairobi boundary immediately. {{company_name}}",
    ),
}


class MessageTemplate(models.Model):
    key = models.CharField(primary_key=True, max_length=40)
    description = models.CharField(max_length=200)
    body = models.TextField(validators=[MinLengthValidator(1), MaxLengthValidator(480)])

    class Meta:
        db_table = "message_templates"
        ordering = ["key"]

    def __str__(self):
        return self.key

    @classmethod
    def ensure_defaults(cls) -> None:
        for key, (description, body) in DEFAULT_TEMPLATES.items():
            if not cls.objects.filter(pk=key).exists():
                cls.objects.get_or_create(pk=key, defaults={"description": description, "body": body})

    @classmethod
    def body_for(cls, key: str) -> str:
        cls.ensure_defaults()
        return cls.objects.get(pk=key).body


class AuditLog(AppendOnlyModel):
    ACTOR_KINDS = [("user", "User"), ("system", "System")]

    id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_id = models.UUIDField(null=True, blank=True)
    actor_kind = models.CharField(max_length=10, choices=ACTOR_KINDS)
    action = models.CharField(max_length=20)
    entity = models.CharField(max_length=40)
    entity_id = models.CharField(max_length=64, null=True, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "audit_log"
        ordering = ["-at", "-id"]
        indexes = [
            models.Index(fields=["entity", "entity_id"], name="audit_entity_idx"),
            models.Index(fields=["actor_id", "-at"], name="audit_actor_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(actor_kind__in=["user", "system"]), name="audit_actor_kind_valid"),
        ]

    def __str__(self):
        return f"{self.action} {self.entity} {self.entity_id}"

    def changed_keys(self) -> list[str]:
        if self.action != "update" or not self.before or not self.after:
            return []
        return [k for k in self.after if k != "updated_at" and self.before.get(k) != self.after.get(k)]
