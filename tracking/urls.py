from django.urls import path

from tracking import views

urlpatterns = [
    path("map/", views.map_page, name="map"),
    path("map/live.json", views.live_json, name="map_live"),
    path("boundary/", views.geofence_page, name="geofence"),
    path("alerts/", views.alerts_page, name="alerts"),
    path("alerts/<uuid:pk>/acknowledge/", views.breach_acknowledge, name="breach_acknowledge"),
    path("gps/webhook/", views.gps_webhook, name="gps_webhook"),
    path("gps/gpsgo/<str:token>/", views.gpsgo_webhook, name="gpsgo_webhook"),
]
