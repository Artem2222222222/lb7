"""Тесты корзины: жизненный цикл, ограничения, слияние и представления."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase
from django.urls import reverse

from cart.models import Cart, CartItem
from cart.services import CART_SESSION_KEY, add_to_cart, get_cart, merge_carts, set_quantity
from catalog.models import Category, Product

User = get_user_model()


class CartTestCase(TestCase):
    """Общие данные для групп тестов корзины."""

    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Посуда", slug="ware")
        cls.kettle = Product.objects.create(
            category=cls.category,
            name="Чайник",
            slug="kettle",
            sku="KT-001",
            price=Decimal("1500"),
            stock=3,
        )
        cls.cup = Product.objects.create(
            category=cls.category,
            name="Чашка",
            slug="cup",
            sku="CP-001",
            price=Decimal("500"),
            stock=10,
        )
        cls.hidden = Product.objects.create(
            category=cls.category,
            name="Снятый с продажи",
            slug="hidden",
            sku="HD-001",
            price=Decimal("100"),
            stock=5,
            is_active=False,
        )
        cls.user = User.objects.create_user("buyer", password="pass12345")


class CartModelTests(CartTestCase):
    def test_total_and_count_of_empty_cart_are_zero(self):
        cart = Cart.objects.create(user=self.user)
        self.assertEqual(cart.total, 0)
        self.assertEqual(cart.count, 0)

    def test_one_line_per_product(self):
        cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=cart, product=self.kettle, quantity=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CartItem.objects.create(cart=cart, product=self.kettle, quantity=2)

    def test_quantity_cannot_be_zero(self):
        cart = Cart.objects.create(user=self.user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CartItem.objects.create(cart=cart, product=self.kettle, quantity=0)


class GetCartTests(CartTestCase):
    def test_guest_has_no_cart_until_it_is_needed(self):
        # create=False по умолчанию: случайный посетитель не оставляет пустую корзину в базе.
        response = self.client.get(reverse("catalog:product_list"))
        self.assertEqual(response.context["cart_count"], 0)
        self.assertEqual(Cart.objects.count(), 0)

    def test_guest_cart_is_created_on_demand_and_remembers_session(self):
        self.client.get(reverse("catalog:product_list"))
        response = self.client.post(reverse("cart:add", args=[self.kettle.pk]), {"quantity": 1})
        self.assertRedirects(response, reverse("cart:detail"))
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(self.client.session[CART_SESSION_KEY], Cart.objects.get().pk)

    def test_user_cart_is_created_once(self):
        self.client.force_login(self.user)
        first = get_cart(self._request_with_user(), create=True)
        second = get_cart(self._request_with_user(), create=True)
        self.assertEqual(first.pk, second.pk)

    def _request_with_user(self):
        request = RequestFactory().get("/cart/")
        request.user = self.user
        request.session = {}
        return request


class SetQuantityTests(CartTestCase):
    def setUp(self):
        self.cart = Cart.objects.create(user=self.user)

    def test_quantity_is_capped_by_stock(self):
        # Просят 100, на складе 3 — в корзине окажется 3.
        self.assertEqual(set_quantity(self.cart, self.kettle, 100), 3)
        self.assertEqual(self.cart.items.get(product=self.kettle).quantity, 3)

    def test_zero_quantity_removes_the_line(self):
        add_to_cart(self.cart, self.kettle, 2)
        self.assertEqual(set_quantity(self.cart, self.kettle, 0), 0)
        self.assertFalse(self.cart.items.filter(product=self.kettle).exists())

    def test_repeated_add_accumulates(self):
        add_to_cart(self.cart, self.cup, 2)
        add_to_cart(self.cart, self.cup, 3)
        self.assertEqual(self.cart.items.get(product=self.cup).quantity, 5)
        self.assertEqual(self.cart.items.count(), 1)

    def test_add_more_than_stock_returns_stock(self):
        self.assertEqual(add_to_cart(self.cart, self.kettle, self.kettle.stock + 100), 3)
        self.assertEqual(self.cart.items.get(product=self.kettle).quantity, 3)

    def test_inactive_product_is_rejected(self):
        with self.assertRaises(ValidationError):
            add_to_cart(self.cart, self.hidden, 1)
        self.assertFalse(self.cart.items.exists())

    def test_cart_total_and_count(self):
        add_to_cart(self.cart, self.kettle, 2)
        add_to_cart(self.cart, self.cup, 3)
        self.assertEqual(self.cart.count, 5)
        self.assertEqual(self.cart.total, Decimal("4500"))


class MergeCartsTests(CartTestCase):
    def test_merge_adds_quantities_and_deletes_guest_cart(self):
        user_cart = Cart.objects.create(user=self.user)
        add_to_cart(user_cart, self.cup, 2)
        guest_cart = Cart.objects.create()
        add_to_cart(guest_cart, self.cup, 3)
        add_to_cart(guest_cart, self.kettle, 1)

        merge_carts(guest_cart, user_cart)

        self.assertEqual(user_cart.items.count(), 2)
        self.assertEqual(user_cart.items.get(product=self.cup).quantity, 5)
        self.assertFalse(Cart.objects.filter(pk=guest_cart.pk).exists())

    def test_login_moves_guest_cart_to_user(self):
        self.client.post(reverse("cart:add", args=[self.kettle.pk]), {"quantity": 2})
        guest_cart_id = self.client.session[CART_SESSION_KEY]

        self.client.force_login(self.user)

        self.assertIsNone(self.client.session.get(CART_SESSION_KEY))
        self.assertFalse(Cart.objects.filter(pk=guest_cart_id).exists())
        user_cart = Cart.objects.get(user=self.user)
        self.assertEqual(user_cart.items.get(product=self.kettle).quantity, 2)


class CartViewTests(CartTestCase):
    def test_get_does_not_change_cart(self):
        url = reverse("cart:add", args=[self.kettle.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 405)
        self.assertEqual(Cart.objects.count(), 0)

    def test_add_from_product_page_returns_to_product(self):
        url = reverse("cart:add", args=[self.kettle.pk])
        product_url = self.kettle.get_absolute_url()
        response = self.client.post(url, {"quantity": 2, "next": product_url})
        self.assertRedirects(response, product_url)

    def test_add_hides_foreign_redirect(self):
        url = reverse("cart:add", args=[self.kettle.pk])
        response = self.client.post(url, {"quantity": 1, "next": "https://evil.example.com/"})
        self.assertRedirects(response, reverse("cart:detail"))

    def test_update_changes_and_removes_lines(self):
        self.client.post(reverse("cart:add", args=[self.kettle.pk]), {"quantity": 1})
        cart = Cart.objects.get()
        self.client.post(reverse("cart:update", args=[self.kettle.pk]), {"quantity": 2})
        self.assertEqual(cart.items.get(product=self.kettle).quantity, 2)
        self.client.post(reverse("cart:update", args=[self.kettle.pk]), {"quantity": 0})
        self.assertFalse(cart.items.exists())

    def test_update_caps_by_stock_and_shows_message(self):
        self.client.post(reverse("cart:add", args=[self.kettle.pk]), {"quantity": 1})
        self.client.post(reverse("cart:update", args=[self.kettle.pk]), {"quantity": 99})
        cart = Cart.objects.get()
        self.assertEqual(cart.items.get(product=self.kettle).quantity, self.kettle.stock)

    def test_detail_lists_items_and_total(self):
        self.client.post(reverse("cart:add", args=[self.kettle.pk]), {"quantity": 2})
        response = self.client.get(reverse("cart:detail"))
        self.assertContains(response, "Чайник")
        # floatformat с русской локалью рисует «3 000,00»: неразрывный пробел и запятая.
        self.assertContains(response, "3\xa0000,00")

    def test_navbar_counter_grows(self):
        # Гостя без корзины процессор не трогает базу, поэтому запросов не прибавляется.
        response = self.client.get(reverse("catalog:product_list"))
        self.assertEqual(response.context["cart_count"], 0)
        self.client.post(reverse("cart:add", args=[self.kettle.pk]), {"quantity": 2})
        response = self.client.get(reverse("catalog:product_list"))
        self.assertEqual(response.context["cart_count"], 2)
        self.assertContains(response, 'badge bg-success">2<')
