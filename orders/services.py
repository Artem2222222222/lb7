"""Сервисный слой заказов: оформление, смена статуса и отмена покупателем."""

import logging
from decimal import Decimal
from functools import partial

from django.db import transaction
from django.db.models import F

from catalog.models import Product, ProductVariant

from .models import Order, OrderItem, OrderStatusLog, PromoCode
from .notifications import send_order_placed, send_status_changed

logger = logging.getLogger(__name__)

COURIER_COST = Decimal("500")
FREE_DELIVERY_FROM = Decimal("5000")


class OrderError(Exception):
    """Операцию с заказом нельзя выполнить. Текст ошибки можно показать пользователю."""


def get_valid_promo(code, *, lock=False):
    """Находит действующий промокод по коду. При lock=True блокирует строку."""
    queryset = PromoCode.objects.select_for_update() if lock else PromoCode.objects
    promo = queryset.filter(code=code.strip().upper()).first()
    if promo is None or not promo.is_valid_now():
        raise OrderError("Промокод не найден или больше не действует.")
    return promo


def delivery_cost_for(method, amount):
    """Стоимость доставки: курьер платный, но бесплатный от суммы FREE_DELIVERY_FROM."""
    if method == Order.Delivery.COURIER and amount < FREE_DELIVERY_FROM:
        return COURIER_COST
    return Decimal("0")


def _unit_price(item, products, variants):
    """Цена позиции: у варианта своя цена, у товара без вариантов — цена товара."""
    variant = variants.get(item.variant_id) if item.variant_id else None
    return variant.price if variant is not None else products[item.product_id].price


@transaction.atomic
def place_order(
    *, user, cart, delivery_method, full_name, phone, email, address="", comment="", promo_code=""
):
    """Оформляет заказ из корзины: списывает остатки, применяет промокод, очищает корзину.

    Исключение OrderError откатывает транзакцию целиком: ни заказ, ни списание остатков,
    ни письмо не остаются.
    """
    items = list(cart.items.select_related("variant"))
    if not items:
        raise OrderError("Корзина пуста.")
    # Ограничение базы courier_order_has_address иначе поймало бы это IntegrityError'ом,
    # то есть ошибкой 500 вместо понятного 400. Правило живёт в сервисе, чтобы его
    # одинаково видели страница оформления, API и любой будущий вход.
    if delivery_method == Order.Delivery.COURIER and not address.strip():
        raise OrderError("Для доставки курьером укажите адрес.")

    # Блокируем строки товаров до конца транзакции. Порядок по pk защищает от взаимоблокировок.
    products = {
        p.pk: p
        for p in Product.objects.select_for_update()
        .filter(pk__in=[item.product_id for item in items])
        .order_by("pk")
    }
    # Варианты блокируем так же: остаток списывается по варианту, а не по товару.
    variant_ids = [item.variant_id for item in items if item.variant_id]
    variants = {
        v.pk: v
        for v in ProductVariant.objects.select_for_update()
        .filter(pk__in=variant_ids)
        .order_by("pk")
    }
    for item in items:
        product = products[item.product_id]
        variant = variants.get(item.variant_id) if item.variant_id else None
        if item.variant_id and variant is None:
            raise OrderError(f"Вариант товара «{product.name}» больше не доступен.")
        if not product.is_active:
            raise OrderError(f"Товар «{product.name}» снят с продажи.")
        if variant is not None and not variant.is_active:
            raise OrderError(f"Вариант «{variant.name}» товара «{product.name}» снят с продажи.")
        # Остаток конкретного варианта: наличие других вариантов покупку не разрешает.
        available = variant.stock if variant is not None else product.stock
        if available < item.quantity:
            if variant is not None:
                raise OrderError(
                    f"Варианта «{variant.name}» товара «{product.name}» "
                    f"осталось только {available} шт."
                )
            raise OrderError(f"Товара «{product.name}» осталось только {available} шт.")

    promo = get_valid_promo(promo_code, lock=True) if promo_code.strip() else None
    subtotal = sum(_unit_price(item, products, variants) * item.quantity for item in items)
    discount = Decimal("0")
    if promo:
        discount = (subtotal * promo.discount_percent / 100).quantize(Decimal("0.01"))
    delivery_cost = delivery_cost_for(delivery_method, subtotal - discount)

    order = Order.objects.create(
        user=user,
        full_name=full_name,
        phone=phone,
        email=email,
        delivery_method=delivery_method,
        address=address,
        comment=comment,
        promo_code=promo,
        subtotal=subtotal,
        discount=discount,
        delivery_cost=delivery_cost,
        total=subtotal - discount + delivery_cost,
    )
    # bulk_create: все позиции уходят одним INSERT, цена и имя сохраняются снимком.
    OrderItem.objects.bulk_create(
        OrderItem(
            order=order,
            product=products[item.product_id],
            variant=variants.get(item.variant_id) if item.variant_id else None,
            product_name=products[item.product_id].name,
            variant_name=variants[item.variant_id].name if item.variant_id else "",
            price=_unit_price(item, products, variants),
            quantity=item.quantity,
        )
        for item in items
    )
    for item in items:
        if item.variant_id:
            ProductVariant.objects.filter(pk=item.variant_id).update(
                stock=F("stock") - item.quantity
            )
        else:
            Product.objects.filter(pk=item.product_id).update(stock=F("stock") - item.quantity)
    if promo:
        PromoCode.objects.filter(pk=promo.pk).update(used_count=F("used_count") + 1)

    OrderStatusLog.objects.create(
        order=order, to_status=order.status, changed_by=user, comment="Заказ оформлен"
    )
    cart.items.all().delete()

    # Письмо уходит только после успешного COMMIT: если транзакция откатится, письма не будет.
    transaction.on_commit(partial(send_order_placed, order.pk))
    logger.info("Оформлен заказ №%s на сумму %s, покупатель %s", order.pk, order.total, user)
    return order


@transaction.atomic
def _apply_transition(order, new_status, *, by, comment=""):
    """Общий код смены статуса: автомат, возврат остатков, журнал и письмо.

    Вызывается только из change_status (менеджер) и mark_paid (шлюз): публичного
    входа в обход автомата нет.
    """
    # Статус читаем по свежей заблокированной строке, а не по объекту из памяти вызывающего.
    order = Order.objects.select_for_update().get(pk=order.pk)
    if not order.can_change_to(new_status):
        raise OrderError(
            f"Заказ №{order.pk}: нельзя перейти из «{order.get_status_display()}» "
            f"в «{Order.Status(new_status).label}»."
        )
    if new_status == Order.Status.CANCELLED:
        # Отмена возвращает товары на склад: остатки не должны «сгорать».
        # Для позиции с вариантом возврат идёт в остаток этого варианта.
        for item in order.items.all():
            if item.variant_id:
                ProductVariant.objects.filter(pk=item.variant_id).update(
                    stock=F("stock") + item.quantity
                )
            else:
                Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)

    old_status = order.status
    order.status = new_status
    order.save(update_fields=["status", "updated_at"])
    OrderStatusLog.objects.create(
        order=order, from_status=old_status, to_status=new_status, changed_by=by, comment=comment
    )
    transaction.on_commit(partial(send_status_changed, order.pk))
    logger.info("Заказ №%s: %s → %s (%s)", order.pk, old_status, new_status, by)
    return order


def change_status(order, new_status, *, by, comment=""):
    """Меняет статус заказа по автомату переходов. Пишет журнал и письмо."""
    # «Оплачен» ставит только подтверждённый webhook шлюза: иначе менеджер мог бы
    # подтвердить неоплаченный заказ и в базе не было бы ни одной записи Payment.
    if new_status == Order.Status.PAID:
        raise OrderError(
            "Статус «Оплачен» ставит только платёжный шлюз: оплатите заказ по ссылке "
            "«Оплатить» в карточке заказа."
        )
    return _apply_transition(order, new_status, by=by, comment=comment)


def mark_paid(order, *, comment="Оплата подтверждена платёжным шлюзом"):
    """Переводит заказ в «Оплачен» по подписанному webhook'у шлюза.

    Отдельный вход, а не change_status: у платежа нет пользователя-инициатора
    (changed_by остаётся пустым), а правило перехода то же — из «Нового».
    """
    return _apply_transition(order, Order.Status.PAID, by=None, comment=comment)


@transaction.atomic
def cancel_by_customer(order, user):
    """Отменяет заказ покупателем: только свой и только пока он «Новый»."""
    # Статус проверяем по свежей заблокированной строке, а не по объекту, загруженному раньше.
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.user_id != user.pk:
        raise OrderError("Это не ваш заказ.")
    if not order.can_be_cancelled_by_customer:
        raise OrderError("Заказ уже в работе, отменить его можно только через менеджера.")
    return change_status(order, Order.Status.CANCELLED, by=user, comment="Отменён покупателем")
