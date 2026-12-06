from django.urls import path

from rentals import views

urlpatterns = [
    path("vehicles/", views.vehicle_list, name="vehicles"),
    path("vehicles/new/", views.vehicle_edit, name="vehicle_new"),
    path("vehicles/<uuid:pk>/edit/", views.vehicle_edit, name="vehicle_edit"),
    path("vehicles/<uuid:pk>/rate/", views.vehicle_rate, name="vehicle_rate"),
    path("clients/", views.client_list, name="clients"),
    path("clients/new/", views.client_edit, name="client_new"),
    path("clients/<uuid:pk>/edit/", views.client_edit, name="client_edit"),
    path("hires/", views.hire_list, name="hires"),
    path("hires/new/", views.hire_new, name="hire_new"),
    path("hires/<uuid:pk>/", views.hire_detail, name="hire_detail"),
    path("hires/<uuid:pk>/payment/", views.hire_payment, name="hire_payment"),
    path("hires/<uuid:pk>/return/", views.hire_return, name="hire_return"),
    path("hires/<uuid:pk>/settle/", views.hire_settle, name="hire_settle"),
    path("hires/<uuid:pk>/cancel/", views.hire_cancel, name="hire_cancel"),
    path("payments/<uuid:pk>/reverse/", views.payment_reverse, name="payment_reverse"),
]
