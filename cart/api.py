"""API корзины: маршруты и представления в одном файле, как в catalog/api.py.

API — ещё один вход в тот же сервисный слой, что и HTML-страницы: правила
(не больше остатка, снятый с продажи товар) живут в cart.services, а не здесь.
Своих permission_classes у представлений нет: действует IsAuthenticated по умолчанию,
то есть корзина в API доступна только вошедшим.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product

from .serializers import AddItemSerializer, CartSerializer, QuantitySerializer
from .services import add_to_cart, get_cart, set_quantity


def cart_response(cart):
    """Готовит ответ «корзина целиком».

    prefetch_related убирает N+1: свойства Cart.total и Cart.count перебирают
    items.all(), и с prefetch вся корзина собирается за два запроса.
    """
    cart = type(cart).objects.prefetch_related("items__product").get(pk=cart.pk)
    return Response(CartSerializer(cart).data)


class CartView(APIView):
    """Текущая корзина покупателя; при первом обращении она создаётся."""

    def get(self, request):
        return cart_response(get_cart(request, create=True))


class CartItemsView(APIView):
    """Добавление товара в корзину."""

    def post(self, request):
        serializer = AddItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart = get_cart(request, create=True)
        add_to_cart(
            cart, serializer.validated_data["product"], serializer.validated_data["quantity"]
        )
        return cart_response(cart)


class CartItemDetailView(APIView):
    """Изменение количества и удаление позиции."""

    def patch(self, request, product_id):
        serializer = QuantitySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart = get_cart(request, create=True)
        product = get_object_or_404(Product, pk=product_id)
        try:
            set_quantity(cart, product, serializer.validated_data["quantity"])
        except DjangoValidationError as error:
            # Ошибка бизнес-правила сервиса превращается в понятный ответ 400.
            raise serializers.ValidationError(error.messages) from error
        return cart_response(cart)

    def delete(self, request, product_id):
        cart = get_cart(request, create=True)
        cart.items.filter(product_id=product_id).delete()
        return cart_response(cart)


urlpatterns = [
    path("cart/", CartView.as_view(), name="api-cart"),
    path("cart/items/", CartItemsView.as_view(), name="api-cart-items"),
    path("cart/items/<int:product_id>/", CartItemDetailView.as_view(), name="api-cart-item"),
]
