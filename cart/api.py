"""API корзины: маршруты и представления в одном файле, как в catalog/api.py.

API — ещё один вход в тот же сервисный слой, что и HTML-страницы: правила
(не больше остатка варианта, снятый с продажи товар или вариант) живут
в cart.services, а не здесь.
Своих permission_classes у представлений нет: действует IsAuthenticated по умолчанию,
то есть корзина в API доступна только вошедшим.

Вариант (доработка №3) передаётся необязательным полем variant в теле запроса
или параметром ?variant= — так старые клиенты и адреса /api/cart/items/<product_id>/
продолжают работать без изменений.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product, ProductVariant

from .models import CartItem
from .serializers import AddItemSerializer, CartSerializer, QuantitySerializer
from .services import add_to_cart, get_cart, set_quantity


def variant_from_request(request, product):
    """Вариант из запроса: поле variant в теле либо параметр ?variant=.

    Пустое значение означает товар без вариантов — поведение лабы №6.
    """
    raw = request.query_params.get("variant") or request.data.get("variant")
    if raw in (None, ""):
        return None
    variant = (
        ProductVariant.objects.filter(pk=raw, product=product).first()
        if str(raw).isdigit()
        else None
    )
    if variant is None:
        raise serializers.ValidationError({"variant": "У этого товара нет такого варианта."})
    return variant


def cart_response(cart):
    """Готовит ответ «корзина целиком».

    prefetch_related убирает N+1: свойства Cart.total и Cart.count перебирают
    items.all(), и с prefetch вся корзина собирается за два запроса. Вместе
    с позицией подгружаются товар и вариант: цена и остаток берутся из варианта.
    """
    items = CartItem.objects.select_related("product", "variant")
    cart = type(cart).objects.prefetch_related(Prefetch("items", queryset=items)).get(pk=cart.pk)
    return Response(CartSerializer(cart).data)


class CartView(APIView):
    """Текущая корзина покупателя; при первом обращении она создаётся."""

    def get(self, request):
        return cart_response(get_cart(request, create=True))


class CartItemsView(APIView):
    """Добавление товара (или варианта товара) в корзину."""

    def post(self, request):
        serializer = AddItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        product = serializer.validated_data["product"]
        variant = variant_from_request(request, product)
        cart = get_cart(request, create=True)
        try:
            add_to_cart(cart, product, serializer.validated_data["quantity"], variant)
        except DjangoValidationError as error:
            # Ошибка бизнес-правила сервиса превращается в понятный ответ 400.
            raise serializers.ValidationError(error.messages) from error
        return cart_response(cart)


class CartItemDetailView(APIView):
    """Изменение количества и удаление позиции; variant различает строки товара."""

    def patch(self, request, product_id):
        serializer = QuantitySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart = get_cart(request, create=True)
        product = get_object_or_404(Product, pk=product_id)
        variant = variant_from_request(request, product)
        try:
            set_quantity(cart, product, serializer.validated_data["quantity"], variant)
        except DjangoValidationError as error:
            # Ошибка бизнес-правила сервиса превращается в понятный ответ 400.
            raise serializers.ValidationError(error.messages) from error
        return cart_response(cart)

    def delete(self, request, product_id):
        cart = get_cart(request, create=True)
        product = get_object_or_404(Product, pk=product_id)
        variant = variant_from_request(request, product)
        cart.items.filter(product=product, variant=variant).delete()
        return cart_response(cart)


urlpatterns = [
    path("cart/", CartView.as_view(), name="api-cart"),
    path("cart/items/", CartItemsView.as_view(), name="api-cart-items"),
    path("cart/items/<int:product_id>/", CartItemDetailView.as_view(), name="api-cart-item"),
]
