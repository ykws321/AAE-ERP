from django.contrib import admin
from django.urls import path

from apps.accounts import views as auth_views

from .api import api

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/csrf", auth_views.csrf),
    path("api/auth/login", auth_views.login_view),
    path("api/auth/login/code", auth_views.login_code_view),
    path("api/auth/logout", auth_views.logout_view),
    path("api/auth/setup-state", auth_views.setup_state),
    path("api/auth/setup", auth_views.setup_view),
    path("api/v1/", api.urls),
]
