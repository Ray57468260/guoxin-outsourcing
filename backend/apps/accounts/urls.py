from django.urls import path
from . import views


urlpatterns = [
    path("session/", views.session),
    path("login/", views.sign_in),
    path("captcha/", views.captcha),
    path("logout/", views.sign_out),
    path("setup/", views.setup),
    path("password/", views.change_password),
    path("users/", views.users),
    path("users/<int:pk>/", views.user_detail),
    path("users/<int:pk>/password/", views.user_password),
]
