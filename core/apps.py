from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Core"

    def ready(self):
        from core import audit
        from core.models import AppSettings, MessageTemplate

        audit.register(AppSettings, MessageTemplate)
