"""Тесты API корзины (часть 6): JWT, права и работа с позициями через сервисный слой.

Проверяется в том числе то, что API не дублирует правила сервисов: количество
ограничивает остаток, снятый с продажи товар не добавить.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient, APITestCase

from cart.models import Cart
from catalog.models import Category, Product

User = get_user_model()


class CartApiTests(APITestCase):
    """Общие данные: товар в наличии, снятый товар и покупатель."""

    @classmethod
    def setUpTestData(cls):
        category = Category.objects.create(name="Книги", slug="books")
        cls.book = Product.objects.create(
            category=category,
            name="Чистый код",
            slug="clean-code",
            sku="BK-1",
            price=Decimal("1000"),
            stock=3,
        )
        cls.archived = Product.objects.create(
            category=category,
            name="Снятая книга",
            slug="archived-book",
            sku="BK-2",
            price=Decimal("500"),
            stock=1,
            is_active=False,
        )
        cls.buyer = User.objects.create_user("buyer", password="pass12345")

    def setUp(self):
        self.client.force_authenticate(self.buyer)

    def add(self, product=None, quantity=1, expected=200):
        response = self.client.post(
            "/api/cart/items/", {"product": (product or self.book).pk, "quantity": quantity}
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def test_anonymous_gets_401(self):
        anonymous = APIClient()
        self.assertEqual(anonymous.get("/api/cart/").status_code, 401)
        self.assertEqual(
            anonymous.post("/api/cart/items/", {"product": self.book.pk}).status_code, 401
        )

    def test_jwt_login_opens_the_cart(self):
        tokens = self.client.post(
            "/api/auth/token/", {"username": "buyer", "password": "pass12345"}
        ).data
        anonymous = APIClient()
        anonymous.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        response = anonymous.get("/api/cart/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, {"items": [], "count": 0, "total": "0.00"})

    def test_added_item_is_returned_with_totals(self):
        data = self.add(quantity=2)
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["total"], "2000.00")
        item = data["items"][0]
        self.assertEqual(item["product_id"], self.book.pk)
        self.assertEqual(item["name"], "Чистый код")
        self.assertEqual(item["price"], "1000.00")
        self.assertEqual(item["quantity"], 2)
        self.assertEqual(item["total"], "2000.00")

    def test_repeated_add_sums_quantities(self):
        self.add(quantity=1)
        data = self.add(quantity=1)
        self.assertEqual(data["items"][0]["quantity"], 2)
        self.assertEqual(self.buyer.cart.items.count(), 1)

    def test_quantity_is_capped_by_stock(self):
        self.add(quantity=3)
        response = self.client.patch(
            f"/api/cart/items/{self.book.pk}/", {"quantity": 10}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["items"][0]["quantity"], 3)

    def test_zero_quantity_removes_the_item(self):
        self.add(quantity=2)
        response = self.client.patch(
            f"/api/cart/items/{self.book.pk}/", {"quantity": 0}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, {"items": [], "count": 0, "total": "0.00"})

    def test_negative_quantity_is_a_validation_error(self):
        self.add()
        response = self.client.patch(
            f"/api/cart/items/{self.book.pk}/", {"quantity": -1}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("quantity", response.data)

    def test_delete_removes_the_item(self):
        self.add(quantity=2)
        response = self.client.delete(f"/api/cart/items/{self.book.pk}/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 0)

    def test_inactive_product_cannot_be_added(self):
        self.add(product=self.archived, expected=400)

    def test_unknown_product_cannot_be_added(self):
        response = self.client.post("/api/cart/items/", {"product": 999_999, "quantity": 1})
        self.assertEqual(response.status_code, 400)
        self.assertIn("product", response.data)

    def test_other_users_cart_is_not_touched(self):
        self.add(quantity=1)
        other = User.objects.create_user("other", password="pass12345")
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get("/api/cart/").data["count"], 0)
        # Корзина покупателя хранится отдельно: у второго пользователя своя.
        self.assertEqual(Cart.objects.count(), 2)
