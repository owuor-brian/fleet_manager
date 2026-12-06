from django.urls import path

from notifications import views

urlpatterns = [
    path("notifications/push/subscribe/", views.push_subscribe, name="push_subscribe"),
    path("notifications/push/unsubscribe/", views.push_unsubscribe, name="push_unsubscribe"),
    path("notifications/dlr/", views.delivery_report, name="delivery_report"),
]
