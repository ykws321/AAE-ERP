from django.contrib import admin

from .models import Client, Contact, ImportBatch


class ContactInline(admin.TabularInline):
    model = Contact
    extra = 0


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "status", "manager_name", "created_at")
    search_fields = ("name", "bin", "contacts__phone")
    list_filter = ("status", "city")
    inlines = [ContactInline]


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = ("file_name", "status", "uploaded_by", "created_at")
    readonly_fields = [field.name for field in ImportBatch._meta.fields]

    def has_add_permission(self, request):
        return False
