from django.contrib import admin

from core.models import AppSettings, AuditLog, MessageTemplate


class ReadOnlyAdmin(admin.ModelAdmin):
    """For records that change only through the app's rules (or never)."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ("at", "actor_kind", "actor_id", "action", "entity", "entity_id")
    list_filter = ("entity", "action", "actor_kind")
    search_fields = ("entity_id",)
    date_hierarchy = "at"


@admin.register(AppSettings)
class AppSettingsAdmin(admin.ModelAdmin):
    list_display = ("company_name", "return_grace_minutes", "stale_after_minutes", "location_retention_days")

    def has_add_permission(self, request):
        return not AppSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MessageTemplate)
class MessageTemplateAdmin(admin.ModelAdmin):
    list_display = ("key", "description")
    readonly_fields = ("key", "description")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
