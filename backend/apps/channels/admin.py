from django.contrib import admin

from .models import Channel, Dialog


@admin.register(Channel)
class ChannelAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "kind", "owner", "state", "mode")
    raw_id_fields = ("owner", "created_by")


@admin.register(Dialog)
class DialogAdmin(admin.ModelAdmin):
    # Текст сообщений консоль не показывает: это переписка людей.
    list_display = ("id", "channel", "title", "client", "is_personal", "last_at")
    raw_id_fields = ("channel", "client")
    exclude = ("last_text",)
