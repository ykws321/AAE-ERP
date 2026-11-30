from django.contrib import admin

from .models import ConnectorToken, SyncRun


@admin.register(ConnectorToken)
class ConnectorTokenAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "created_at", "last_seen_at")
    fields = ("name", "is_active")
    readonly_fields = ("name",)

    def has_add_permission(self, request):
        return False  # ключ создаёт команда onec_token: она показывает его 1 раз


@admin.register(SyncRun)
class SyncRunAdmin(admin.ModelAdmin):
    list_display = ("run", "token", "started_at", "finished_at")
    readonly_fields = [field.name for field in SyncRun._meta.fields]

    def has_add_permission(self, request):
        return False
