"""Тесты API заказов (часть 6): JWT, права, чужие заказы и автомат статусов.

test_jwt_login_and_create_order проходит путь настоящего мобильного клиента:
логин → токен в заголовке → корзина → заказ. Остальные тесты для краткости
используют force_authenticate.
"""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from catalog.models import Category, Product
from orders.models import Order, PromoCode
from orders.services import mark_paid
from orders.validators import PHONE_ERROR
from payments.tests.helpers import post_webhook, webhook_payload

User = get_user_model()

MANAGER_GROUP = "Менеджеры магазина"


class OrderApiTests(APITestCase):
    """Общие данные: товар, два покупателя и менеджер с правами группы."""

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
        cls.other = User.objects.create_user("other", password="pass12345")
        cls.manager = User.objects.create_user("manager", password="pass12345", is_staff=True)
        # setup_groups вызывается прямо из теста через call_command — ещё одна причина
        # держать настройку групп в команде, а не в data-миграции.
        call_command("setup_groups", stdout=StringIO())
        cls.manager.groups.add(Group.objects.get(name=MANAGER_GROUP))

    def setUp(self):
        # setUpTestData выполняется один раз на класс: остатки в памяти устаревают
        # после списания их в предыдущем тесте.
        self.book.refresh_from_db()

    def buy(self, user, quantity=1, **overrides):
        """Корзина плюс оформление заказа под указанным пользователем."""
        self.client.force_authenticate(user)
        response = self.client.post(
            "/api/cart/items/", {"product": self.book.pk, "quantity": quantity}
        )
        self.assertEqual(response.status_code, 200, response.data)
        data = {
            "full_name": "Покупатель",
            "phone": "8 (913) 000-00-00",
            "email": "b@example.com",
            "delivery_method": "pickup",
        }
        data.update(overrides)
        response = self.client.post("/api/orders/", data)
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def test_anonymous_gets_401(self):
        anonymous = APIClient()
        self.assertEqual(anonymous.get("/api/orders/").status_code, 401)
        self.assertEqual(anonymous.get("/api/employees/").status_code, 401)
        # Каталог открыт: он публичный и в API.
        self.assertEqual(anonymous.get("/api/catalog/products/").status_code, 200)

    def test_jwt_login_and_create_order(self):
        tokens = self.client.post(
            "/api/auth/token/", {"username": "buyer", "password": "pass12345"}
        ).data
        self.assertIn("access", tokens)
        self.assertIn("refresh", tokens)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        cart = self.client.post(
            "/api/cart/items/", {"product": self.book.pk, "quantity": 2}, format="json"
        ).data
        self.assertEqual(cart["total"], "2000.00")

        response = self.client.post(
            "/api/orders/",
            {
                "full_name": "Покупатель",
                "phone": "8 (913) 000-00-00",
                "email": "b@example.com",
                "delivery_method": "courier",
            },
            format="json",
        )
        # Курьер без адреса: правило сервиса place_order, а не исключение базы.
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["detail"], "Для доставки курьером укажите адрес.")

        response = self.client.post(
            "/api/orders/",
            {
                "full_name": "Покупатель",
                "phone": "8 (913) 000-00-00",
                "email": "b@example.com",
                "delivery_method": "courier",
                "address": "ул. Каменская, 56",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["total"], "2500.00")  # 2000 + 500 доставка
        # Номер сохранён нормализованным, а не так, как его ввёл клиент.
        self.assertEqual(response.data["phone"], "+79130000000")
        self.assertEqual(response.data["items"][0]["product_name"], "Чистый код")
        # Журнал: заказ оформлен, смена статуса — автором заказа.
        self.assertEqual(len(response.data["history"]), 1)
        self.assertEqual(response.data["history"][0]["to_status"], "new")

    def test_refresh_token_returns_new_access(self):
        tokens = self.client.post(
            "/api/auth/token/", {"username": "buyer", "password": "pass12345"}
        ).data
        response = self.client.post(
            "/api/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("access", response.data)

        broken = self.client.post(
            "/api/auth/token/refresh/", {"refresh": "not-a-token"}, format="json"
        )
        self.assertEqual(broken.status_code, 401)

    def test_wrong_password_gets_401(self):
        response = self.client.post(
            "/api/auth/token/", {"username": "buyer", "password": "wrong"}, format="json"
        )
        self.assertEqual(response.status_code, 401)

    def test_customer_sees_only_own_orders(self):
        own = self.buy(self.buyer)
        alien = self.buy(self.other)
        self.client.force_authenticate(self.buyer)
        ids = [order["id"] for order in self.client.get("/api/orders/").data["results"]]
        self.assertEqual(ids, [own])
        # Чужой заказ для покупателя не существует — 404, а не 403.
        self.assertEqual(self.client.get(f"/api/orders/{alien}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/orders/{alien}/cancel/").status_code, 404)

    def test_manager_sees_every_order(self):
        self.buy(self.buyer)
        self.buy(self.other)
        self.client.force_authenticate(self.manager)
        self.assertEqual(self.client.get("/api/orders/").data["count"], 2)

    def test_only_manager_can_change_status(self):
        order_id = self.buy(self.buyer)
        # Доработка №8: подтвердить можно только оплаченный заказ, поэтому сначала платёж.
        mark_paid(Order.objects.get(pk=order_id))
        url = f"/api/orders/{order_id}/status/"

        self.client.force_authenticate(self.buyer)
        response = self.client.post(url, {"status": "confirmed"}, format="json")
        self.assertEqual(response.status_code, 403, response.data)
        self.assertIn("менеджеры магазина", response.data["detail"])

        self.client.force_authenticate(self.manager)
        response = self.client.post(
            url, {"status": "confirmed", "comment": "Позвонили"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Order.objects.get(pk=order_id).status, "confirmed")
        # В журнале: оформление, оплата шлюзом и подтверждение менеджером.
        self.assertEqual(len(response.data["history"]), 3)
        self.assertEqual(response.data["history"][1]["to_status"], "paid")
        self.assertIsNone(response.data["history"][1]["changed_by"])
        self.assertEqual(response.data["history"][2]["changed_by"], "manager")

        # Недопустимый переход по автомату статусов — 400 с текстом.
        response = self.client.post(url, {"status": "new"}, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("нельзя перейти", response.data["detail"])

    def test_manager_can_filter_orders_by_status(self):
        order_id = self.buy(self.buyer)
        self.client.force_authenticate(self.manager)
        self.assertEqual(self.client.get("/api/orders/", {"status": "new"}).data["count"], 1)
        mark_paid(Order.objects.get(pk=order_id))
        self.client.post(f"/api/orders/{order_id}/status/", {"status": "confirmed"}, format="json")
        self.assertEqual(self.client.get("/api/orders/", {"status": "new"}).data["count"], 0)
        self.assertEqual(self.client.get("/api/orders/", {"status": "confirmed"}).data["count"], 1)

    def test_manager_cannot_mark_an_order_paid_through_the_api(self):
        order_id = self.buy(self.buyer)
        self.client.force_authenticate(self.manager)

        response = self.client.post(
            f"/api/orders/{order_id}/status/", {"status": "paid"}, format="json"
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("платёжный шлюз", response.data["detail"])
        self.assertEqual(Order.objects.get(pk=order_id).status, "new")

    def test_order_response_shows_the_payment_state(self):
        order_id = self.buy(self.buyer)
        self.client.force_authenticate(self.buyer)

        data = self.client.get(f"/api/orders/{order_id}/").data
        self.assertIsNone(data["payment_status"])
        self.assertEqual(data["payments"], [])
        self.assertEqual(data["payment_url"], f"http://testserver/payments/gateway/{order_id}/")

        post_webhook(self.client, webhook_payload(Order.objects.get(pk=order_id)))

        data = self.client.get(f"/api/orders/{order_id}/").data
        self.assertEqual(data["status"], "paid")
        self.assertEqual(data["payment_status"], "succeeded")
        self.assertIsNone(data["payment_url"])
        self.assertEqual(data["payments"][0]["external_id"], "gw-test-1")

    def test_checkout_without_cart_is_a_validation_error(self):
        self.client.force_authenticate(self.buyer)
        response = self.client.post(
            "/api/orders/",
            {
                "full_name": "Покупатель",
                "phone": "8 (913) 000-00-00",
                "email": "b@example.com",
                "delivery_method": "pickup",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["detail"], "Корзина пуста.")

    def test_invalid_phone_is_rejected_by_the_api(self):
        self.client.force_authenticate(self.buyer)
        cart = self.client.post("/api/cart/items/", {"product": self.book.pk, "quantity": 1})
        self.assertEqual(cart.status_code, 200, cart.data)

        response = self.client.post(
            "/api/orders/",
            {
                "full_name": "Покупатель",
                "phone": "звонить после 18",
                "email": "b@example.com",
                "delivery_method": "pickup",
            },
            format="json",
        )

        # Django ValidationError, не переведённая в DRF, дала бы 500 вместо 400.
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["phone"], [PHONE_ERROR])
        self.assertFalse(Order.objects.exists())

    def test_customer_can_cancel_own_order(self):
        order_id = self.buy(self.buyer)
        self.client.force_authenticate(self.buyer)
        response = self.client.post(f"/api/orders/{order_id}/cancel/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "cancelled")
        # Отмена возвращает товары на склад.
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 5)

    def test_order_is_read_only(self):
        order_id = self.buy(self.buyer)
        self.client.force_authenticate(self.buyer)
        url = f"/api/orders/{order_id}/"
        self.assertEqual(
            self.client.patch(url, {"status": "delivered"}, format="json").status_code, 405
        )
        self.assertEqual(self.client.put(url, {}, format="json").status_code, 405)
        self.assertEqual(self.client.delete(url).status_code, 405)

    def test_promo_code_gives_a_discount(self):
        now = timezone.now()
        PromoCode.objects.create(
            code="sale10",
            discount_percent=10,
            valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=1),
        )
        order_id = self.buy(self.buyer, promo_code="sale10")
        self.client.force_authenticate(self.buyer)
        data = self.client.get(f"/api/orders/{order_id}/").data
        self.assertEqual(data["discount"], "100.00")
        self.assertEqual(data["total"], "900.00")
        self.assertEqual(data["promo_code"], "SALE10 (−10%)")

    def test_employees_api_is_closed_for_customers(self):
        self.client.force_authenticate(self.buyer)
        self.assertEqual(self.client.get("/api/employees/").status_code, 403)
        # Менеджер магазина тоже не видит сотрудников: у его группы нет view_employee.
        self.client.force_authenticate(self.manager)
        self.assertEqual(self.client.get("/api/employees/").status_code, 403)
        # Суперпользователь проходит: у него есть все права.
        root = User.objects.create_superuser("root", "root@example.com", "pass12345")
        self.client.force_authenticate(root)
        self.assertEqual(self.client.get("/api/employees/").status_code, 200)
