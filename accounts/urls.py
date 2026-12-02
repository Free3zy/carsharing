from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from . import views, verification_views

app_name = "accounts"
urlpatterns = [
    path("profile/", verification_views.profile, name="profile"),
    path("clients/", verification_views.checks, name="client_checks"),
    path("clients/<int:pk>/", verification_views.review, name="client_review"),
    path("documents/<int:pk>/<str:side>/", verification_views.document, name="client_document"),
    path("login/", views.RoleLoginView.as_view(), name="login"),
    path("register/", views.register, name="register"),
    path("logout/", LogoutView.as_view(), name="logout"),
]
