from django.contrib import admin

from .models import Deal, Task


@admin.register(Deal)
class DealAdmin(admin.ModelAdmin):
    list_display = ("id", "client", "funnel", "stage", "result", "owner", "due_at")
    list_filter = ("funnel", "result", "stage")
    raw_id_fields = ("client", "owner", "created_by")


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ("id", "deal", "kind", "title", "assignee", "due_at", "state")
    list_filter = ("state",)
    raw_id_fields = ("deal", "assignee", "done_by", "created_by")
