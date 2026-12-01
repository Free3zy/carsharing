from django.urls import path

from . import staff_views, views
from .availability import car_availability


app_name = "rentals"

urlpatterns = [
    path(
        "staff/",
        staff_views.dashboard,
        name="staff_dashboard",
    ),
    path(
        "staff/rentals/",
        staff_views.rentals,
        name="staff_rentals",
    ),
    path(
        "staff/rentals/<int:pk>/",
        staff_views.rental_detail,
        name="staff_rental_detail",
    ),
    path(
        "staff/rentals/<int:pk>/action/",
        staff_views.rental_action,
        name="staff_rental_action",
    ),
    path(
        "staff/contacts/",
        staff_views.contacts,
        name="staff_contacts",
    ),
    path(
        "staff/contacts/<int:pk>/status/",
        staff_views.contact_action,
        name="staff_contact_action",
    ),
    path(
        "staff/maintenance/",
        staff_views.maintenance,
        name="staff_maintenance",
    ),
    path(
        "staff/maintenance/add/",
        staff_views.maintenance_add,
        name="staff_maintenance_add",
    ),
    path(
        "staff/maintenance/<int:pk>/cancel/",
        staff_views.maintenance_cancel,
        name="staff_maintenance_cancel",
    ),
    path(
        "",
        views.fleet,
        name="fleet",
    ),
    path(
        "cars/<int:car_id>/availability/",
        car_availability,
        name="car_availability",
    ),
    path(
        "cars/<int:car_id>/",
        views.car_detail,
        name="car_detail",
    ),
    path(
        "cars/<int:car_id>/book/",
        views.book_car,
        name="book",
    ),
    path(
        "contact-request/",
        views.contact_request,
        name="contact_request",
    ),
    path(
        "contact-request/success/",
        views.contact_success,
        name="contact_success",
    ),
    path(
        "rentals/",
        views.my_rentals,
        name="mine",
    ),
    path(
        "rentals/<int:pk>/",
        views.detail,
        name="detail",
    ),
]