"""Сериализаторы корзины для API.

Обычные Serializer, а не ModelSerializer: ответ — не одна модель, а корзина целиком
с итогами по строкам, которые считает сервисный слой.

Поля variant_id и variant_name добавлены доработкой №3. Старые ключи (product_id, name,
price, quantity, total) не изменились: у товара без вариантов вариант равен null,
а name и price по-прежнему описывают товар.
"""

from rest_framework import serializers

from catalog.models import Product


class CartItemSerializer(serializers.Serializer):
    """Позиция корзины: id и название товара берём из связанного объекта."""

    product_id = serializers.IntegerField(source="product.pk")
    name = serializers.CharField(source="product.name")
    price = serializers.DecimalField(source="unit_price", max_digits=10, decimal_places=2)
    quantity = serializers.IntegerField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    variant_id = serializers.SerializerMethodField()
    variant_name = serializers.SerializerMethodField()

    def get_variant_id(self, item):
        return item.variant_id

    def get_variant_name(self, item):
        return item.variant.name if item.variant_id else None


class CartSerializer(serializers.Serializer):
    """Корзина целиком: позиции, количество штук и сумма."""

    items = CartItemSerializer(many=True)
    count = serializers.IntegerField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)


class AddItemSerializer(serializers.Serializer):
    """Добавление товара: DRF сам проверит, что товар существует и активен.

    variant необязателен: товар без вариантов кладётся в корзину как раньше,
    товар с вариантами без variant отклоняется сервисом с понятным текстом.
    """

    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.active())
    quantity = serializers.IntegerField(min_value=1, default=1)


class QuantitySerializer(serializers.Serializer):
    """Новое количество товара в корзине; 0 удаляет позицию."""

    quantity = serializers.IntegerField(min_value=0)
