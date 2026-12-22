from django.contrib import admin
from django.shortcuts import redirect
from django.urls import path

from apps.accounts import views as auth_views

from .api import api


def admin_login(request, extra_context=None):
    """Вход в консоль Django — только через экран входа CRM (T40).

    Своя форма входа консоли обходила лимит попыток и второй фактор. Владелец платформы входит
    в CRM, и та же сессия открывает /admin/.
    """
    return redirect("/")


admin.site.login = admin_login

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/csrf", auth_views.csrf),
    path("api/auth/login", auth_views.login_view),
    path("api/auth/login/code", auth_views.login_code_view),
    path("api/auth/logout", auth_views.logout_view),
    path("api/auth/alive", auth_views.alive_view),
    path("api/auth/lock", auth_views.lock_view),
    path("api/auth/unlock", auth_views.unlock_view),
    path("api/auth/view/end", auth_views.view_end_view),
    path("api/auth/setup-state", auth_views.setup_state),
    path("api/auth/setup", auth_views.setup_view),
    path("api/v1/", api.urls),
]
