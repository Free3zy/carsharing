from django.urls import path

from . import views


app_name = "rentals"

urlpatterns = [
    path("", views.fleet, name="fleet"),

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

    path("rentals/", views.my_rentals, name="mine"),
    path(
        "rentals/<int:pk>/",
        views.detail,
        name="detail",
    ),
]