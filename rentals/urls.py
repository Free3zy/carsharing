from django.urls import path
from . import views

app_name = "rentals"
urlpatterns = [
    path("", views.fleet, name="fleet"),
    path("cars/<int:car_id>/book/", views.book_car, name="book"),
    path("rentals/", views.my_rentals, name="mine"),
    path("rentals/<int:pk>/", views.detail, name="detail"),
]
