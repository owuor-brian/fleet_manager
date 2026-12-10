import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q

PHONE_REGEX = r"^\+254[17][0-9]{8}$"


class Role(models.TextChoices):
    OWNER = "owner", "Owner"
    STAFF = "staff", "Staff"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("An email address is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("role", Role.STAFF)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        """`manage.py createsuperuser` makes an Owner with full admin access."""
        extra["role"] = Role.OWNER
        extra["is_superuser"] = True
        return self._create(email, password, **extra)


class OwnerRequiredError(ValidationError):
    pass


class User(AbstractBaseUser, PermissionsMixin):
    """A person who signs in. Role decides what they may do (FR-R1 to FR-R3)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=120, blank=True, default="")
    phone = models.CharField(
        max_length=13, null=True, blank=True, help_text="Kenyan mobile number for SMS alerts, e.g. +254712345678"
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STAFF)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_demo = models.BooleanField(default=False, editable=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        db_table = "users"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(phone__isnull=True) | Q(phone__regex=PHONE_REGEX), name="users_phone_kenyan"),
            models.CheckConstraint(condition=Q(role__in=["owner", "staff"]), name="users_role_valid"),
        ]

    def __str__(self):
        return self.full_name or self.email

    @property
    def is_owner(self) -> bool:
        return self.is_active and self.role == Role.OWNER

    @property
    def is_staff(self) -> bool:
        """Django admin access: owners only."""
        return self.is_owner

    @property
    def role_label(self) -> str:
        return Role(self.role).label

    def has_perm(self, perm, obj=None):
        if self.is_owner:
            return True
        return super().has_perm(perm, obj)

    def has_module_perms(self, app_label):
        if self.is_owner:
            return True
        return super().has_module_perms(app_label)

    # Never leave the business without an active owner.
    def _was_active_owner(self) -> bool:
        if self._state.adding:
            return False
        old = type(self)._base_manager.filter(pk=self.pk).values("role", "is_active").first()
        return bool(old and old["role"] == Role.OWNER and old["is_active"])

    @staticmethod
    def _other_owner_exists(exclude_pk) -> bool:
        return User._base_manager.filter(role=Role.OWNER, is_active=True).exclude(pk=exclude_pk).exists()

    def save(self, *args, **kwargs):
        from core.audit import purge_allowed

        with transaction.atomic():
            if (
                not purge_allowed()
                and self._was_active_owner()
                and not self.is_owner
                and not self._other_owner_exists(self.pk)
            ):
                raise OwnerRequiredError("At least one active owner is required.")
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        from core.audit import purge_allowed

        with transaction.atomic():
            if not purge_allowed() and self._was_active_owner() and not self._other_owner_exists(self.pk):
                raise OwnerRequiredError("At least one active owner is required.")
            return super().delete(*args, **kwargs)


class Throttle(models.Model):
    """One rate-limit counter (see accounts/throttle.py). The key is a hash, so
    no email or IP address is stored here."""

    key = models.CharField(max_length=64, primary_key=True)
    hits = models.PositiveIntegerField(default=0)
    window_start = models.DateTimeField(db_index=True)

    class Meta:
        db_table = "sign_in_throttle"
