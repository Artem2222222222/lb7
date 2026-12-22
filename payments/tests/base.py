"""Общие данные тестов платежей: товар, покупатель и менеджер."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from catalog.models import Category, Product
from orders.models import Order

User = get_user_model()


class PaymentTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        category = Category.objects.create(name="Книги", slug="books")
        cls.book = Product.objects.create(
            category=category,
            name="Чистый код",
            slug="clean-code",
            sku="BK-1",
            price=Decimal("1000"),
            stock=5,
        )
        cls.buyer = User.objects.create_user("buyer", password="pass12345")
        cls.manager = User.objects.create_user("manager", password="pass12345", is_staff=True)

    def make_order(self, *, status=Order.Status.NEW, total=Decimal("1000"), user=None, **overrides):
        """Заказ без прохождения сервиса: для проверок платежей и автомата статусов."""
        defaults = {
            "user": user or self.buyer,
            "status": status,
            "full_name": "Иван Петров",
            "phone": "+79130000000",
            "email": "buyer@example.com",
            "subtotal": total,
            "total": total,
        }
        return Order.objects.create(**{**defaults, **overrides})
