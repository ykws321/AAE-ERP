from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Журнал только для чтения: записи нельзя добавить, изменить или удалить."""

    list_display = ("created_at", "action", "actor_email", "object_type", "object_id", "ip")
    list_filter = ("action",)
    search_fields = ("actor_email", "action", "object_id")
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
