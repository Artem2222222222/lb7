"""Бизнес-логика корзины: получение корзины посетителя, количества и слияние при входе.

Правило вариантов живёт здесь, а не во view: в корзину кладётся вариант товара,
а количество ограничивается остатком именно варианта (лаба №7, доработка №3).
"""

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Cart, CartItem

CART_SESSION_KEY = "cart_id"


def get_cart(request, create=False):
    """Корзина текущего посетителя. При create=False может вернуть None."""
    if request.user.is_authenticated:
        if create:
            return Cart.objects.get_or_create(user=request.user)[0]
        return Cart.objects.filter(user=request.user).first()

    cart_id = request.session.get(CART_SESSION_KEY)
    cart = Cart.objects.filter(pk=cart_id, user__isnull=True).first() if cart_id else None
    if cart is None and create:
        cart = Cart.objects.create()
        request.session[CART_SESSION_KEY] = cart.pk
    return cart


def resolve_variant(product, variant=None):
    """Определяет вариант покупки: явный выбор либо товар без вариантов (тогда None).

    Товар с вариантами купить «вообще» нельзя: покупатель обязан выбрать вариант,
    иначе непонятно, чей остаток списывать.
    """
    if variant is not None:
        if variant.product_id != product.pk:
            raise ValidationError("Этот вариант относится к другому товару.")
        if not variant.is_active:
            raise ValidationError("Этот вариант снят с продажи.")
        return variant
    if product.has_variants:
        raise ValidationError("Выберите вариант товара.")
    return None


def set_quantity(cart, product, quantity, variant=None):
    """Ставит количество позиции в корзине, но не больше остатка.

    Остаток берётся у варианта, если он выбран, иначе у товара (лаба №6).
    """
    if not product.is_active:
        raise ValidationError("Товар снят с продажи.")
    variant = resolve_variant(product, variant)
    available = variant.stock if variant is not None else product.stock
    quantity = min(quantity, available)
    if quantity <= 0:
        CartItem.objects.filter(cart=cart, product=product, variant=variant).delete()
        return 0
    CartItem.objects.update_or_create(
        cart=cart, product=product, variant=variant, defaults={"quantity": quantity}
    )
    cart.save(update_fields=["updated_at"])
    return quantity


def add_to_cart(cart, product, quantity=1, variant=None):
    """Увеличивает количество варианта в корзине. Возвращает фактическое количество."""
    current = (
        cart.items.filter(product=product, variant=variant)
        .values_list("quantity", flat=True)
        .first()
        or 0
    )
    return set_quantity(cart, product, current + quantity, variant)


@transaction.atomic
def merge_carts(source, target):
    """Переносит товары из корзины гостя в корзину пользователя и удаляет корзину гостя."""
    for item in source.items.select_related("product", "variant"):
        add_to_cart(target, item.product, item.quantity, item.variant)
    source.delete()
