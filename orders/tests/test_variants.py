"""Тесты заказов с вариантами (доработка №3).

Проверяется приёмка: нельзя купить больше остатка конкретного варианта при наличии
других, снимок позиции заказа содержит название варианта, отмена возвращает остаток
именно варианту — в той же транзакции, что и оформление.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from cart.models import Cart
from cart.services import add_to_cart
from catalog.models import Category, Product, ProductVariant
from orders.models import Order, OrderStatusLog
from orders.services import OrderError, cancel_by_customer, change_status, place_order

User = get_user_model()


class OrderVariantTestCase(TestCase):
    """Общие данные: футболка с вариантами S (2 шт., 1000 ₽) и L (5 шт., 1200 ₽)."""

    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Одежда", slug="clothes")
        cls.tshirt = Product.objects.create(
            category=cls.category,
            name="Футболка",
            slug="tshirt",
            sku="TS-1",
            price=Decimal("1000"),
            stock=0,
        )
        cls.small = ProductVariant.objects.create(
            product=cls.tshirt, name="S, чёрная", sku="TS-1-S", price=Decimal("1000"), stock=2
        )
        cls.large = ProductVariant.objects.create(
            product=cls.tshirt, name="L, чёрная", sku="TS-1-L", price=Decimal("1200"), stock=5
        )
        cls.user = User.objects.create_user("buyer", password="pass12345")
        cls.manager = User.objects.create_user("manager", password="pass12345")

    def setUp(self):
        self.cart = Cart.objects.create(user=self.user)
        self.tshirt.refresh_from_db()
        self.small.refresh_from_db()
        self.large.refresh_from_db()
        self.order_fields = {
            "user": self.user,
            "delivery_method": Order.Delivery.PICKUP,
            "full_name": "Иван Петров",
            "phone": "+79130000000",
            "email": "buyer@example.com",
        }

    def place(self, variant=None, quantity=1, **overrides):
        """Кладёт вариант в корзину и оформляет заказ вместе с отложенными on_commit."""
        add_to_cart(self.cart, self.tshirt, quantity, variant)
        with self.captureOnCommitCallbacks(execute=True):
            return place_order(cart=self.cart, **{**self.order_fields, **overrides})


class PlaceOrderWithVariantTests(OrderVariantTestCase):
    def test_item_snapshots_variant_name_and_variant_price(self):
        order = self.place(self.large, quantity=2)
        item = order.items.get()
        self.assertEqual(item.product_name, "Футболка")
        self.assertEqual(item.variant, self.large)
        self.assertEqual(item.variant_name, "L, чёрная")
        self.assertEqual(item.price, Decimal("1200"))
        self.assertEqual(order.subtotal, Decimal("2400"))

        # Вариант переименовали — снимок в заказе не меняется.
        ProductVariant.objects.filter(pk=self.large.pk).update(name="L, графит")
        order.refresh_from_db()
        self.assertEqual(order.items.get().variant_name, "L, чёрная")

    def test_order_decreases_only_the_chosen_variant(self):
        self.place(self.small, quantity=2)
        self.small.refresh_from_db()
        self.large.refresh_from_db()
        self.tshirt.refresh_from_db()
        self.assertEqual(self.small.stock, 0)
        self.assertEqual(self.large.stock, 5)
        # Собственный остаток товара не трогаем: продаётся вариант.
        self.assertEqual(self.tshirt.stock, 0)
        self.assertFalse(self.cart.items.exists())

    def test_cannot_buy_more_than_variant_stock_while_another_variant_has_stock(self):
        # В корзине 2 шт. варианта S, затем остаток S уменьшили до 1.
        add_to_cart(self.cart, self.tshirt, 2, self.small)
        ProductVariant.objects.filter(pk=self.small.pk).update(stock=1)

        with self.assertRaises(OrderError) as error:
            place_order(cart=self.cart, **self.order_fields)

        self.assertIn("Варианта «S, чёрная»", str(error.exception))
        self.assertIn("осталось только 1 шт.", str(error.exception))
        # Наличие варианта L (5 шт.) покупку не разрешает, и транзакция откатывается.
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderStatusLog.objects.count(), 0)
        self.small.refresh_from_db()
        self.large.refresh_from_db()
        self.assertEqual(self.small.stock, 1)
        self.assertEqual(self.large.stock, 5)
        self.assertEqual(self.cart.items.count(), 1)

    def test_inactive_variant_rolls_back(self):
        add_to_cart(self.cart, self.tshirt, 1, self.small)
        ProductVariant.objects.filter(pk=self.small.pk).update(is_active=False)

        with self.assertRaisesMessage(OrderError, "снят с продажи"):
            place_order(cart=self.cart, **self.order_fields)

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.cart.items.count(), 1)
        self.small.refresh_from_db()
        self.assertEqual(self.small.stock, 2)

    def test_two_variants_in_one_order_are_two_positions(self):
        add_to_cart(self.cart, self.tshirt, 1, self.small)
        add_to_cart(self.cart, self.tshirt, 2, self.large)
        with self.captureOnCommitCallbacks(execute=True):
            order = place_order(cart=self.cart, **self.order_fields)

        self.assertEqual(order.items.count(), 2)
        self.assertEqual(order.subtotal, Decimal("3400"))
        self.assertEqual(
            sorted(order.items.values_list("variant_name", flat=True)),
            ["L, чёрная", "S, чёрная"],
        )
        self.small.refresh_from_db()
        self.large.refresh_from_db()
        self.assertEqual(self.small.stock, 1)
        self.assertEqual(self.large.stock, 3)

    def test_email_mentions_the_variant(self):
        self.place(self.small, quantity=2)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Футболка (S, чёрная) × 2 =", mail.outbox[0].body)


class CancelWithVariantTests(OrderVariantTestCase):
    def test_cancel_returns_stock_to_the_variant(self):
        order = self.place(self.small, quantity=2)
        self.small.refresh_from_db()
        self.assertEqual(self.small.stock, 0)

        change_status(order, Order.Status.CANCELLED, by=self.manager)

        self.small.refresh_from_db()
        self.large.refresh_from_db()
        self.assertEqual(self.small.stock, 2)
        # Чужой вариант отмену не замечает.
        self.assertEqual(self.large.stock, 5)

    def test_customer_cancel_returns_stock_to_the_variant(self):
        order = self.place(self.large, quantity=3)
        self.large.refresh_from_db()
        self.assertEqual(self.large.stock, 2)

        cancel_by_customer(order, self.user)

        order.refresh_from_db()
        self.large.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(self.large.stock, 5)

    def test_cancelled_order_of_two_variants_returns_both_stocks(self):
        add_to_cart(self.cart, self.tshirt, 2, self.small)
        add_to_cart(self.cart, self.tshirt, 1, self.large)
        with self.captureOnCommitCallbacks(execute=True):
            order = place_order(cart=self.cart, **self.order_fields)

        change_status(order, Order.Status.CANCELLED, by=self.manager)

        self.small.refresh_from_db()
        self.large.refresh_from_db()
        self.assertEqual(self.small.stock, 2)
        self.assertEqual(self.large.stock, 5)


class OrderVariantStorefrontTests(OrderVariantTestCase):
    def test_checkout_page_and_order_card_show_the_variant(self):
        add_to_cart(self.cart, self.tshirt, 1, self.large)
        self.client.force_login(self.user)

        checkout = self.client.get(reverse("orders:checkout"))
        self.assertContains(checkout, "Футболка — L, чёрная × 1")

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("orders:checkout"),
                {
                    "full_name": "Иван Петров",
                    "phone": "+79130000000",
                    "email": "buyer@example.com",
                    "delivery_method": Order.Delivery.PICKUP,
                    "address": "",
                    "comment": "",
                    "promo_code": "",
                },
            )

        order = Order.objects.get()
        detail = self.client.get(order.get_absolute_url())
        self.assertContains(detail, "Вариант: L, чёрная")


class OrderVariantApiTests(OrderVariantTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def buy(self, variant, quantity, expected=201):
        response = self.api.post(
            "/api/cart/items/",
            {"product": self.tshirt.pk, "variant": variant.pk, "quantity": quantity},
        )
        self.assertEqual(response.status_code, 200, response.data)
        response = self.api.post(
            "/api/orders/",
            {
                "full_name": "Покупатель",
                "phone": "8 (913) 000-00-00",
                "email": "b@example.com",
                "delivery_method": "pickup",
            },
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response

    def test_api_order_contains_the_variant_snapshot(self):
        response = self.buy(self.large, 2)
        item = response.data["items"][0]
        self.assertEqual(item["variant"], self.large.pk)
        self.assertEqual(item["variant_name"], "L, чёрная")
        self.assertEqual(item["price"], "1200.00")
        self.assertEqual(response.data["total"], "2400.00")
        self.large.refresh_from_db()
        self.assertEqual(self.large.stock, 3)

    def test_api_rejects_order_when_the_variant_ran_out(self):
        self.api.post(
            "/api/cart/items/",
            {"product": self.tshirt.pk, "variant": self.small.pk, "quantity": 2},
        )
        ProductVariant.objects.filter(pk=self.small.pk).update(stock=1)

        response = self.api.post(
            "/api/orders/",
            {
                "full_name": "Покупатель",
                "phone": "8 (913) 000-00-00",
                "email": "b@example.com",
                "delivery_method": "pickup",
            },
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("осталось только 1 шт.", str(response.data))
        self.assertFalse(Order.objects.exists())
        self.small.refresh_from_db()
        self.assertEqual(self.small.stock, 1)
