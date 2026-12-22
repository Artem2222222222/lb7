"""Сериализаторы заказов: для чтения и для записи — разные.

OrderSerializer целиком только для чтения: суммы, статус и историю считает сервер,
и клиент не должен иметь возможности их прислать. CheckoutSerializer принимает ровно
то, что вводит покупатель, — те же поля, что у CheckoutForm.
"""

from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework import serializers

from payments.serializers import PaymentSerializer

from .models import Order, OrderItem, OrderStatusLog
from .validators import normalize_phone


class OrderItemSerializer(serializers.ModelSerializer):
    """Позиция заказа: имя, название варианта и цена — снимок на момент оформления."""

    total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = [
            "product",
            "product_name",
            "variant",
            "variant_name",
            "price",
            "quantity",
            "total",
        ]


class OrderStatusLogSerializer(serializers.ModelSerializer):
    """Запись журнала: кто сменил статус, когда и почему."""

    changed_by = serializers.StringRelatedField()

    class Meta:
        model = OrderStatusLog
        fields = ["from_status", "to_status", "changed_by", "comment", "created_at"]


class OrderSerializer(serializers.ModelSerializer):
    """Заказ целиком, только на чтение."""

    items = OrderItemSerializer(many=True, read_only=True)
    history = OrderStatusLogSerializer(many=True, read_only=True)
    # Платежи (доработка №8): клиент видит попытки оплаты, но присылать их не может.
    payments = PaymentSerializer(many=True, read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    payment_status = serializers.SerializerMethodField()
    payment_url = serializers.SerializerMethodField()
    promo_code = serializers.StringRelatedField()

    class Meta:
        model = Order
        fields = [
            "id",
            "status",
            "status_display",
            "payment_status",
            "payment_url",
            "payments",
            "full_name",
            "phone",
            "email",
            "delivery_method",
            "address",
            "comment",
            "promo_code",
            "subtotal",
            "discount",
            "delivery_cost",
            "total",
            "items",
            "history",
            "created_at",
        ]
        read_only_fields = fields

    def get_payment_status(self, obj):
        """Статус последней попытки оплаты. None — оплату ещё не начинали."""
        payment = obj.payments.first()
        return payment.status if payment else None

    def get_payment_url(self, obj):
        """Ссылка на страницу-заглушку шлюза для покупателя заказа."""
        request = self.context.get("request")
        if request is not None and obj.user_id != request.user.pk:
            # Менеджеру ссылка не нужна: страница оплаты открывается только владельцу.
            return None
        if not obj.can_be_paid_by_customer:
            return None
        url = reverse("payments:gateway", args=[obj.pk])
        # Абсолютный адрес удобнее мобильному клиенту; без запроса отдаём относительный.
        return request.build_absolute_uri(url) if request is not None else url


class CheckoutSerializer(serializers.ModelSerializer):
    """Данные покупателя при оформлении заказа.

    Ключи validated_data совпадают с параметрами place_order. Правила вроде
    «курьеру нужен адрес» проверяет не сериализатор, а сервис: он общий для
    страницы, API и любого будущего входа.
    """

    promo_code = serializers.CharField(max_length=30, required=False, allow_blank=True)

    class Meta:
        model = Order
        fields = [
            "full_name",
            "phone",
            "email",
            "delivery_method",
            "address",
            "comment",
            "promo_code",
        ]

    def validate_phone(self, value):
        # DRF не понимает ValidationError из Django и вернул бы 500,
        # поэтому переводим её в serializers.ValidationError — ответ 400 у поля phone.
        try:
            return normalize_phone(value)
        except ValidationError as error:
            raise serializers.ValidationError(error.messages) from error


class StatusChangeSerializer(serializers.Serializer):
    """Смена статуса менеджером: новый статус и необязательный комментарий."""

    status = serializers.ChoiceField(choices=Order.Status.choices)
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True)
