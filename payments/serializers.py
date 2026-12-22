"""Сериализатор платежа: клиент видит итог попытки, но не может его прислать."""

from rest_framework import serializers

from .models import Payment


class PaymentSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    method_display = serializers.CharField(source="get_method_display", read_only=True)

    class Meta:
        model = Payment
        # payload в ответ не попадает: это внутренний след запроса шлюза.
        fields = [
            "id",
            "amount",
            "method",
            "method_display",
            "status",
            "status_display",
            "external_id",
            "created_at",
            "paid_at",
        ]
        read_only_fields = fields
