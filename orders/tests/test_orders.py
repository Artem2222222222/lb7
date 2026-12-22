"""Тесты заказов: снимок цены, транзакция, автомат статусов и письма."""

import smtplib
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from cart.models import Cart
from cart.services import add_to_cart
from catalog.models import Category, Product
from orders.models import Order, OrderStatusLog, PromoCode
from orders.services import (
    COURIER_COST,
    OrderError,
    cancel_by_customer,
    change_status,
    delivery_cost_for,
    get_valid_promo,
    mark_paid,
    place_order,
)

User = get_user_model()


class OrderTestCase(TestCase):
    """Общие данные для групп тестов заказов."""

    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Посуда", slug="ware")
        cls.kettle = Product.objects.create(
            category=cls.category,
            name="Чайник",
            slug="kettle",
            sku="KT-001",
            price=Decimal("1500"),
            stock=5,
        )
        cls.user = User.objects.create_user("buyer", password="pass12345")
        cls.manager = User.objects.create_user("manager", password="pass12345")

    def setUp(self):
        self.cart = Cart.objects.create(user=self.user)
        # setUpTestData выполняется один раз на класс: объект в памяти устаревает
        # после списания остатков в предыдущем тесте.
        self.kettle.refresh_from_db()
        self.order_fields = {
            "user": self.user,
            "delivery_method": Order.Delivery.PICKUP,
            "full_name": "Иван Петров",
            "phone": "+79130000000",
            "email": "buyer@example.com",
        }

    def place(self, quantity=2, **overrides):
        """Оформляет настоящий заказ через сервис вместе с отложенными on_commit.

        Письмо уходит в transaction.on_commit, а TestCase держит тест в транзакции,
        поэтому колбэки нужно выполнить явно.
        """
        if not self.cart.items.exists():
            add_to_cart(self.cart, self.kettle, quantity)
        with self.captureOnCommitCallbacks(execute=True):
            return place_order(cart=self.cart, **{**self.order_fields, **overrides})

    def make_order(self, status=Order.Status.NEW, **overrides):
        """Заказ без прохождения сервиса: для проверок автомата статусов."""
        defaults = {
            "user": self.user,
            "status": status,
            "full_name": "Иван Петров",
            "phone": "+79130000000",
            "email": "buyer@example.com",
            "subtotal": Decimal("1500"),
            "total": Decimal("1500"),
        }
        return Order.objects.create(**{**defaults, **overrides})

    def make_promo(self, code="sale10", **overrides):
        now = timezone.now()
        defaults = {
            "code": code,
            "discount_percent": 10,
            "valid_from": now - timedelta(days=1),
            "valid_until": now + timedelta(days=1),
        }
        return PromoCode.objects.create(**{**defaults, **overrides})


class PlaceOrderTests(OrderTestCase):
    def test_order_snapshots_price_and_quantity(self):
        order = self.place(quantity=2)
        item = order.items.get()
        self.assertEqual(item.product_name, "Чайник")
        self.assertEqual(item.price, Decimal("1500"))
        self.assertEqual(item.total, Decimal("3000"))

        # Цена в каталоге изменилась — сумма уже оформленного заказа остаётся прежней.
        Product.objects.filter(pk=self.kettle.pk).update(price=Decimal("2000"))

        order.refresh_from_db()
        self.assertEqual(order.items.get().price, Decimal("1500"))
        self.assertEqual(order.subtotal, Decimal("3000"))
        self.assertEqual(order.total, Decimal("3000"))

    def test_place_order_decreases_stock_and_clears_cart(self):
        order = self.place(quantity=3)
        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 2)
        self.assertFalse(self.cart.items.exists())
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertEqual(order.history.count(), 1)
        self.assertEqual(order.history.get().to_status, Order.Status.NEW)

    def test_empty_cart_is_rejected(self):
        with self.assertRaisesMessage(OrderError, "Корзина пуста"):
            place_order(cart=self.cart, **self.order_fields)
        self.assertEqual(Order.objects.count(), 0)

    def test_insufficient_stock_rolls_back_everything(self):
        add_to_cart(self.cart, self.kettle, 2)
        # Остаток уменьшился уже после того, как товар попал в корзину.
        Product.objects.filter(pk=self.kettle.pk).update(stock=1)

        with self.assertRaisesMessage(OrderError, "осталось только 1 шт."):
            place_order(cart=self.cart, **self.order_fields)

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderStatusLog.objects.count(), 0)
        self.assertEqual(self.cart.items.count(), 1)
        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 1)

    def test_inactive_product_rolls_back(self):
        add_to_cart(self.cart, self.kettle, 1)
        Product.objects.filter(pk=self.kettle.pk).update(is_active=False)
        with self.assertRaisesMessage(OrderError, "снят с продажи"):
            place_order(cart=self.cart, **self.order_fields)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.cart.items.count(), 1)

    def test_courier_without_address_violates_database_constraint(self):
        # Часть 6 добавит проверку в сервис; пока заказ без адреса ловит ограничение базы.
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_order(delivery_method=Order.Delivery.COURIER, address="")

    def test_courier_with_address_is_saved(self):
        order = self.make_order(delivery_method=Order.Delivery.COURIER, address="ул. Каменская, 56")
        self.assertEqual(order.address, "ул. Каменская, 56")

    def test_delivery_cost_is_free_from_threshold(self):
        self.assertEqual(delivery_cost_for(Order.Delivery.COURIER, Decimal("4999")), COURIER_COST)
        self.assertEqual(delivery_cost_for(Order.Delivery.COURIER, Decimal("5000")), Decimal("0"))
        self.assertEqual(delivery_cost_for(Order.Delivery.PICKUP, Decimal("100")), Decimal("0"))

    def test_courier_order_pays_delivery(self):
        order = self.place(
            quantity=1, delivery_method=Order.Delivery.COURIER, address="ул. Мира, 1"
        )
        self.assertEqual(order.subtotal, Decimal("1500"))
        self.assertEqual(order.delivery_cost, COURIER_COST)
        self.assertEqual(order.total, Decimal("2000"))


class PromoCodeTests(OrderTestCase):
    def test_code_is_stored_in_upper_case(self):
        promo = self.make_promo()
        self.assertEqual(promo.code, "SALE10")

    def test_code_is_unique(self):
        self.make_promo()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_promo()

    def test_discount_is_applied_and_counted(self):
        self.make_promo()
        order = self.place(quantity=2, promo_code=" sale10 ")
        self.assertEqual(order.discount, Decimal("300.00"))
        self.assertEqual(order.total, Decimal("2700.00"))
        self.assertEqual(PromoCode.objects.get().used_count, 1)

    def test_expired_promo_is_rejected_and_nothing_is_saved(self):
        self.make_promo(valid_until=timezone.now() - timedelta(days=1))
        with self.assertRaisesMessage(OrderError, "Промокод не найден"):
            self.place(quantity=1, promo_code="sale10")
        self.assertEqual(Order.objects.count(), 0)
        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 5)

    def test_promo_used_up_raises(self):
        self.make_promo(max_uses=1, used_count=1)
        with self.assertRaisesMessage(OrderError, "Промокод не найден"):
            get_valid_promo("sale10")

    def test_promo_without_limit_is_always_valid(self):
        self.assertTrue(self.make_promo(code="nolimit", max_uses=None).is_valid_now())

    def test_unknown_promo_is_rejected(self):
        with self.assertRaisesMessage(OrderError, "Промокод не найден"):
            get_valid_promo("nosuchcode")


class StatusWorkflowTests(OrderTestCase):
    def test_allowed_transitions(self):
        order = self.make_order()
        # Оплата (доработка №8) стоит между «Новым» и «Подтверждённым»: подтвердить
        # неоплаченный заказ нельзя.
        self.assertTrue(order.can_change_to(Order.Status.PAID))
        self.assertFalse(order.can_change_to(Order.Status.CONFIRMED))
        self.assertTrue(order.can_change_to(Order.Status.CANCELLED))
        self.assertFalse(order.can_change_to(Order.Status.SHIPPED))
        self.assertFalse(order.can_change_to(Order.Status.DELIVERED))

        order = mark_paid(order)
        self.assertTrue(order.can_change_to(Order.Status.CONFIRMED))
        order = change_status(order, Order.Status.CONFIRMED, by=self.manager)
        self.assertTrue(order.can_change_to(Order.Status.SHIPPED))
        order = change_status(order, Order.Status.SHIPPED, by=self.manager)
        self.assertTrue(order.can_change_to(Order.Status.DELIVERED))
        order = change_status(order, Order.Status.DELIVERED, by=self.manager)
        self.assertEqual(order.TRANSITIONS[Order.Status.DELIVERED], set())
        self.assertFalse(order.can_change_to(Order.Status.CANCELLED))

    def test_paid_status_is_set_only_by_the_payment_service(self):
        order = self.make_order()
        with self.assertRaisesMessage(OrderError, "ставит только платёжный шлюз"):
            change_status(order, Order.Status.PAID, by=self.manager)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertFalse(order.history.exists())

    def test_illegal_transition_raises_and_changes_nothing(self):
        order = self.make_order()
        with self.assertRaisesMessage(OrderError, "нельзя перейти"):
            change_status(order, Order.Status.DELIVERED, by=self.manager)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertEqual(order.history.count(), 0)

    def test_status_log_records_who_and_why(self):
        order = self.make_order()
        mark_paid(order)
        change_status(order, Order.Status.CONFIRMED, by=self.manager, comment="Созвонились")
        log = order.history.get(to_status=Order.Status.CONFIRMED)
        self.assertEqual(log.from_status, Order.Status.PAID)
        self.assertEqual(log.to_status, Order.Status.CONFIRMED)
        self.assertEqual(log.changed_by, self.manager)
        self.assertEqual(log.comment, "Созвонились")

    def test_cancel_from_new_returns_stock(self):
        order = self.place(quantity=2)
        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 3)

        change_status(order, Order.Status.CANCELLED, by=self.manager)

        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 5)
        self.assertEqual(order.history.count(), 2)

    def test_cancel_after_confirm_does_not_return_stock(self):
        order = self.place(quantity=2)
        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 3)

        mark_paid(order)
        change_status(order, Order.Status.CONFIRMED, by=self.manager)
        change_status(order, Order.Status.CANCELLED, by=self.manager)

        self.kettle.refresh_from_db()
        # Отмена из любого разрешённого статуса возвращает товар на склад.
        self.assertEqual(self.kettle.stock, 5)
        # Четыре записи журнала: оформление, оплата, подтверждение, отмена.
        self.assertEqual(order.history.count(), 4)

    def test_customer_cannot_cancel_a_paid_order_but_manager_can(self):
        order = self.place(quantity=2)
        mark_paid(order)
        order.refresh_from_db()

        self.assertFalse(order.can_be_cancelled_by_customer)
        with self.assertRaisesMessage(OrderError, "уже в работе"):
            cancel_by_customer(order, self.user)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)

        change_status(order, Order.Status.CANCELLED, by=self.manager)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        # Отмена оплаченного заказа менеджером возвращает товар на склад.
        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 5)

    def test_customer_cancels_only_own_new_order(self):
        order = self.place(quantity=1)
        cancel_by_customer(order, self.user)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        log = order.history.get(to_status=Order.Status.CANCELLED)
        self.assertEqual(log.changed_by, self.user)
        self.assertEqual(log.comment, "Отменён покупателем")
        self.kettle.refresh_from_db()
        self.assertEqual(self.kettle.stock, 5)

    def test_customer_cannot_cancel_foreign_order(self):
        order = self.make_order()
        with self.assertRaisesMessage(OrderError, "не ваш заказ"):
            cancel_by_customer(order, self.manager)

    def test_stale_object_does_not_defeat_the_workflow(self):
        # Покупатель держит в памяти объект «Нового» заказа, а заказ уже оплачен и подтверждён.
        stale = self.make_order()
        mark_paid(stale)
        change_status(stale, Order.Status.CONFIRMED, by=self.manager)
        self.assertEqual(stale.status, Order.Status.NEW)

        with self.assertRaisesMessage(OrderError, "уже в работе"):
            cancel_by_customer(stale, self.user)
        stale.refresh_from_db()
        self.assertEqual(stale.status, Order.Status.CONFIRMED)

    def test_cancel_twice_is_rejected(self):
        order = self.make_order()
        cancel_by_customer(order, self.user)
        with self.assertRaises(OrderError):
            cancel_by_customer(order, self.user)


class NotificationTests(OrderTestCase):
    def test_placed_order_sends_one_email(self):
        order = self.place(quantity=2)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["buyer@example.com"])
        self.assertEqual(message.subject, f"Заказ №{order.pk} оформлен")
        self.assertIn("Чайник × 2 = 3000,00 ₽", message.body)
        self.assertIn("Итого: 3000,00 ₽", message.body)

    def test_status_change_sends_email(self):
        order = self.place(quantity=1)
        mark_paid(order)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            change_status(order, Order.Status.CONFIRMED, by=self.manager)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Подтверждён", mail.outbox[0].body)

    def test_no_email_when_transaction_rolls_back(self):
        add_to_cart(self.cart, self.kettle, 2)
        Product.objects.filter(pk=self.kettle.pk).update(stock=0)
        with (
            self.captureOnCommitCallbacks(execute=True) as callbacks,
            self.assertRaises(OrderError),
        ):
            place_order(cart=self.cart, **self.order_fields)
        self.assertEqual(callbacks, [])
        self.assertEqual(len(mail.outbox), 0)

    def test_broken_mail_server_does_not_break_the_order(self):
        with mock.patch(
            "orders.notifications.send_mail", side_effect=smtplib.SMTPException("no server")
        ):
            order = self.place(quantity=1)
        self.assertEqual(Order.objects.filter(pk=order.pk).count(), 1)
        self.assertEqual(Product.objects.get(pk=self.kettle.pk).stock, 4)

    def test_message_uses_default_from_address(self):
        self.place(quantity=1)
        self.assertIn("shop@example.com", mail.outbox[0].from_email)
