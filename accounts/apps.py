from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "People"

    def ready(self):
        from accounts import signals  # noqa: F401 - registers the sign-in rate-limit handlers
        from accounts.models import User
        from core import audit

        audit.register(User)
