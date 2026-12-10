from django.contrib import admin

from accounts.forms import ThrottledAdminAuthenticationForm
from accounts.models import User

# The admin sign-in page gets the same lockout as the app's own.
admin.site.login_form = ThrottledAdminAuthenticationForm


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    """Use Settings > People in the app to add people and set passwords."""

    list_display = ("email", "full_name", "role", "is_active", "phone", "created_at")
    list_filter = ("role", "is_active")
    search_fields = ("email", "full_name", "phone")
    fields = ("email", "full_name", "phone", "role", "is_active", "last_login", "created_at")
    # Roles and sign-in access change on Settings > People, which keeps one active owner.
    readonly_fields = ("email", "role", "is_active", "last_login", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
