"""Панель платежей: только просмотр — платёж это след операции шлюза, а не поле ввода."""

from django.contrib import admin

from .models import Payment


class PaymentInline(admin.TabularInline):
    """Платежи заказа: менеджер видит, оплачен ли заказ и чем именно."""

    model = Payment
    extra = 0
    can_delete = False
    fields = ("created_at", "amount", "method", "status", "external_id", "paid_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("external_id", "order", "created_at", "amount", "method", "status")
    list_filter = ("status", "method", "created_at")
    list_select_related = ("order",)
    search_fields = ("external_id", "order__pk", "order__full_name")
    date_hierarchy = "created_at"
    readonly_fields = (
        "order",
        "amount",
        "method",
        "status",
        "external_id",
        "payload",
        "created_at",
        "paid_at",
    )

    def has_add_permission(self, request):
        # Платёж создаёт шлюз: ручная запись сломала бы связь «оплата ↔ заказ».
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        # Просмотр разрешён (право payments.view_payment), правка — нет.
        return False
