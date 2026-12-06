from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Fleet Manager administration"
admin.site.site_title = "Fleet Manager admin"

urlpatterns = [
    path("", include("core.urls")),
    path("", include("accounts.urls")),
    path("", include("rentals.urls")),
    path("", include("tracking.urls")),
    path("", include("notifications.urls")),
    path("admin/", admin.site.urls),
]
