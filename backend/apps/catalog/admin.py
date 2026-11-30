from django.contrib import admin

from .models import PriceType, Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    """Только чтение: товар меняют в 1С."""

    list_display = ("name", "code", "unit", "is_active", "synced_at")
    search_fields = ("name", "code", "article")
    list_filter = ("is_active",)
    readonly_fields = [field.name for field in Product._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PriceType)
class PriceTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "currency", "is_active")
    readonly_fields = [field.name for field in PriceType._meta.fields]

    def has_add_permission(self, request):
        return False
