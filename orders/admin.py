"""Панель менеджера: заказы и промокоды в admin с урезанными правами.

Менеджер отдела продаж подтверждает и отгружает заказы, но не удаляет их,
не меняет суммы и не «перепрыгивает» через статус: смена статуса идёт только
действиями, а они вызывают тот же сервис, что и API.
"""

from django.contrib import admin, messages

from payments.admin import PaymentInline
from payments.models import Payment

from .models import Order, OrderItem, OrderStatusLog, PromoCode
from .services import OrderError, change_status


class OrderItemInline(admin.TabularInline):
    """Состав заказа — только для чтения: суммы зафиксированы при оформлении."""

    model = OrderItem
    extra = 0
    can_delete = False
    # variant_name — снимок: менеджер видит, какой именно вариант купили.
    readonly_fields = ("product", "product_name", "variant_name", "price", "quantity")

    def has_add_permission(self, request, obj=None):
        return False


class OrderStatusLogInline(admin.TabularInline):
    """Журнал статусов — только для чтения: его пишет сервис, а не человек."""

    model = OrderStatusLog
    extra = 0
    can_delete = False
    readonly_fields = ("created_at", "from_status", "to_status", "changed_by", "comment")

    def has_add_permission(self, request, obj=None):
        return False


def _status_action(status, description):
    """Фабрика действий: четыре почти одинаковые операции без копирования кода.

    __name__ должен быть уникальным — по нему admin различает действия.
    """

    @admin.action(description=description, permissions=["change"])
    def action(modeladmin, request, queryset):
        done = 0
        for order in queryset:
            try:
                change_status(order, status, by=request.user, comment="Через панель менеджера")
                done += 1
            except OrderError as error:
                # Недопустимый переход — предупреждение по конкретному заказу,
                # остальные выбранные обрабатываются дальше.
                modeladmin.message_user(request, str(error), messages.WARNING)
        if done:
            modeladmin.message_user(request, f"Обновлено заказов: {done}", messages.SUCCESS)

    action.__name__ = f"mark_{status}"
    return action


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "pk",
        "created_at",
        "user",
        "full_name",
        "status",
        "is_paid",
        "delivery_method",
        "total",
    )
    list_filter = ("status", "delivery_method", "created_at")
    list_select_related = ("user",)
    search_fields = ("pk", "full_name", "phone", "email", "user__username")
    date_hierarchy = "created_at"
    inlines = [OrderItemInline, OrderStatusLogInline, PaymentInline]
    # Статус в readonly_fields: иначе менеджер поставит «Доставлен» новому заказу,
    # минуя проверку переходов, возврат на склад и запись в журнал.
    readonly_fields = (
        "user",
        "status",
        "promo_code",
        "subtotal",
        "discount",
        "delivery_cost",
        "total",
        "created_at",
        "updated_at",
    )
    actions = [
        _status_action(Order.Status.CONFIRMED, "Подтвердить"),
        _status_action(Order.Status.SHIPPED, "Передать в доставку"),
        _status_action(Order.Status.DELIVERED, "Отметить доставленными"),
        _status_action(Order.Status.CANCELLED, "Отменить (вернуть товары на склад)"),
    ]

    def get_queryset(self, request):
        # prefetch: колонка «Оплачен» не должна давать отдельный запрос на каждую строку.
        return super().get_queryset(request).prefetch_related("payments")

    @admin.display(boolean=True, description="Оплачен")
    def is_paid(self, obj):
        """Есть ли у заказа успешный платёж: менеджер видит это прямо в списке."""
        return any(payment.status == Payment.Status.SUCCEEDED for payment in obj.payments.all())

    def has_delete_permission(self, request, obj=None):
        # Заказ не удаляет никто, даже суперпользователь: ошибочный заказ отменяют,
        # он остаётся в истории.
        return False


@admin.register(PromoCode)
class PromoCodeAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "discount_percent",
        "valid_from",
        "valid_until",
        "used_count",
        "max_uses",
        "is_active",
    )
    list_filter = ("is_active",)
    search_fields = ("code",)
