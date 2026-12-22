"""Тесты корзины с вариантами (доработка №3).

Главное правило: количество ограничивает остаток выбранного варианта, а не сумма
остатков товара и не остаток соседнего варианта.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from cart.models import Cart, CartItem
from cart.services import add_to_cart, merge_carts, set_quantity
from catalog.models import Category, Product, ProductVariant

User = get_user_model()


class CartVariantTestCase(TestCase):
    """Общие данные: футболка с вариантами S (2 шт.) и L (5 шт.) и чашка без вариантов."""

    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Одежда", slug="clothes")
        cls.tshirt = Product.objects.create(
            category=cls.category,
            name="Футболка",
            slug="tshirt",
            sku="TS-1",
            price=Decimal("1000"),
            # Собственный остаток товара в продаже не участвует: у товара есть варианты.
            stock=99,
        )
        cls.small = ProductVariant.objects.create(
            product=cls.tshirt, name="S, чёрная", sku="TS-1-S", price=Decimal("1000"), stock=2
        )
        cls.large = ProductVariant.objects.create(
            product=cls.tshirt, name="L, чёрная", sku="TS-1-L", price=Decimal("1200"), stock=5
        )
        cls.cup = Product.objects.create(
            category=cls.category,
            name="Чашка",
            slug="cup",
            sku="CP-1",
            price=Decimal("500"),
            stock=10,
        )
        cls.user = User.objects.create_user("buyer", password="pass12345")

    def setUp(self):
        self.cart = Cart.objects.create(user=self.user)
        self.small.refresh_from_db()
        self.large.refresh_from_db()


class SetQuantityWithVariantTests(CartVariantTestCase):
    def test_quantity_is_capped_by_the_chosen_variant(self):
        # Просят 10 футболок варианта S, у него 2 шт., у варианта L — 5 шт.
        # Ни чужой вариант, ни остаток товара (99) покупку не разрешают.
        self.assertEqual(set_quantity(self.cart, self.tshirt, 10, self.small), 2)
        self.assertEqual(self.cart.items.get(variant=self.small).quantity, 2)
        self.assertEqual(self.cart.items.count(), 1)

    def test_product_without_variants_still_uses_its_own_stock(self):
        self.assertEqual(set_quantity(self.cart, self.cup, 100), 10)

    def test_two_variants_of_one_product_are_two_lines(self):
        add_to_cart(self.cart, self.tshirt, 2, self.small)
        add_to_cart(self.cart, self.tshirt, 3, self.large)
        self.assertEqual(self.cart.items.count(), 2)
        self.assertEqual(self.cart.count, 5)
        # Цена берётся у варианта: 2 × 1000 + 3 × 1200.
        self.assertEqual(self.cart.total, Decimal("5600"))

    def test_zero_quantity_removes_only_the_chosen_variant(self):
        add_to_cart(self.cart, self.tshirt, 1, self.small)
        add_to_cart(self.cart, self.tshirt, 1, self.large)
        self.assertEqual(set_quantity(self.cart, self.tshirt, 0, self.small), 0)
        self.assertFalse(self.cart.items.filter(variant=self.small).exists())
        self.assertTrue(self.cart.items.filter(variant=self.large).exists())

    def test_product_with_variants_cannot_be_added_without_a_choice(self):
        with self.assertRaisesMessage(ValidationError, "Выберите вариант товара"):
            add_to_cart(self.cart, self.tshirt, 1)
        self.assertFalse(self.cart.items.exists())

    def test_variant_of_another_product_is_rejected(self):
        foreign = ProductVariant.objects.create(
            product=self.cup, name="Большая", sku="CP-1-L", price=Decimal("600"), stock=3
        )
        with self.assertRaisesMessage(ValidationError, "относится к другому товару"):
            add_to_cart(self.cart, self.tshirt, 1, foreign)
        self.assertFalse(self.cart.items.exists())

    def test_inactive_variant_is_rejected(self):
        hidden = ProductVariant.objects.create(
            product=self.tshirt,
            name="XXL, серая",
            sku="TS-1-XXL",
            price=Decimal("1100"),
            stock=4,
            is_active=False,
        )
        with self.assertRaisesMessage(ValidationError, "снят с продажи"):
            add_to_cart(self.cart, self.tshirt, 1, hidden)
        self.assertFalse(self.cart.items.exists())

    def test_one_line_per_variant_is_enforced_by_the_database(self):
        CartItem.objects.create(cart=self.cart, product=self.tshirt, variant=self.small, quantity=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CartItem.objects.create(
                cart=self.cart, product=self.tshirt, variant=self.small, quantity=2
            )

    def test_one_line_per_product_still_works_without_variants(self):
        CartItem.objects.create(cart=self.cart, product=self.cup, quantity=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CartItem.objects.create(cart=self.cart, product=self.cup, quantity=2)


class MergeCartsWithVariantsTests(CartVariantTestCase):
    def test_merge_keeps_the_variant(self):
        add_to_cart(self.cart, self.tshirt, 1, self.small)
        guest_cart = Cart.objects.create()
        add_to_cart(guest_cart, self.tshirt, 2, self.small)
        add_to_cart(guest_cart, self.tshirt, 3, self.large)

        merge_carts(guest_cart, self.cart)

        self.assertEqual(self.cart.items.count(), 2)
        # Остаток варианта S равен 2 шт., поэтому 1 + 2 обрезается до 2.
        self.assertEqual(self.cart.items.get(variant=self.small).quantity, 2)
        self.assertEqual(self.cart.items.get(variant=self.large).quantity, 3)
        self.assertFalse(Cart.objects.filter(pk=guest_cart.pk).exists())


class CartVariantViewTests(CartVariantTestCase):
    """Гостевая корзина создаётся самими страницами, поэтому ищем её по user__isnull."""

    def guest_cart(self):
        return Cart.objects.get(user__isnull=True)

    def test_add_through_the_storefront_is_capped_by_variant_stock(self):
        response = self.client.post(
            reverse("cart:add", args=[self.tshirt.pk]),
            {"quantity": 10, "variant": self.small.pk},
        )
        self.assertRedirects(response, reverse("cart:detail"))
        self.assertEqual(self.guest_cart().items.get(variant=self.small).quantity, 2)

    def test_cart_page_shows_the_chosen_variant(self):
        self.client.post(
            reverse("cart:add", args=[self.tshirt.pk]),
            {"quantity": 1, "variant": self.large.pk},
        )
        response = self.client.get(reverse("cart:detail"))
        self.assertContains(response, "L, чёрная")
        self.assertContains(response, "TS-1-L")
        self.assertContains(response, "1\xa0200,00")

    def test_update_changes_only_the_requested_variant(self):
        for variant in (self.small, self.large):
            self.client.post(
                reverse("cart:add", args=[self.tshirt.pk]),
                {"quantity": 1, "variant": variant.pk},
            )
        self.client.post(
            reverse("cart:update", args=[self.tshirt.pk]),
            {"quantity": 4, "variant": self.large.pk},
        )
        cart = self.guest_cart()
        self.assertEqual(cart.items.get(variant=self.small).quantity, 1)
        self.assertEqual(cart.items.get(variant=self.large).quantity, 4)

    def test_unknown_variant_is_reported_without_breaking_the_page(self):
        response = self.client.post(
            reverse("cart:add", args=[self.tshirt.pk]),
            {"quantity": 1, "variant": self.cup.pk},
            follow=True,
        )
        self.assertContains(response, "нет такого варианта")
        self.assertFalse(self.guest_cart().items.exists())


class CartVariantApiTests(CartVariantTestCase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def test_api_adds_the_variant_and_returns_it(self):
        response = self.api.post(
            "/api/cart/items/",
            {"product": self.tshirt.pk, "variant": self.large.pk, "quantity": 2},
        )
        self.assertEqual(response.status_code, 200, response.data)
        item = response.data["items"][0]
        self.assertEqual(item["variant_id"], self.large.pk)
        self.assertEqual(item["variant_name"], "L, чёрная")
        # Цена — варианта, а не товара (у товара 1000).
        self.assertEqual(item["price"], "1200.00")
        self.assertEqual(item["total"], "2400.00")

    def test_api_caps_quantity_by_variant_stock(self):
        response = self.api.post(
            "/api/cart/items/",
            {"product": self.tshirt.pk, "variant": self.small.pk, "quantity": 50},
        )
        self.assertEqual(response.data["items"][0]["quantity"], 2)

    def test_api_rejects_a_product_with_variants_without_a_choice(self):
        response = self.api.post("/api/cart/items/", {"product": self.tshirt.pk, "quantity": 1})
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("Выберите вариант товара.", str(response.data))

    def test_api_rejects_a_variant_of_another_product(self):
        response = self.api.post(
            "/api/cart/items/",
            {"product": self.tshirt.pk, "variant": self.cup.pk, "quantity": 1},
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("variant", response.data)

    def test_api_patch_and_delete_work_with_the_variant_parameter(self):
        self.api.post(
            "/api/cart/items/",
            {"product": self.tshirt.pk, "variant": self.small.pk, "quantity": 1},
        )
        self.api.post(
            "/api/cart/items/",
            {"product": self.tshirt.pk, "variant": self.large.pk, "quantity": 1},
        )

        patched = self.api.patch(
            f"/api/cart/items/{self.tshirt.pk}/?variant={self.large.pk}",
            {"quantity": 5},
            format="json",
        )
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data["count"], 6)

        removed = self.api.delete(f"/api/cart/items/{self.tshirt.pk}/?variant={self.small.pk}")
        self.assertEqual(removed.status_code, 200, removed.data)
        self.assertEqual([item["variant_id"] for item in removed.data["items"]], [self.large.pk])

    def test_api_without_variants_keeps_lab6_behaviour(self):
        response = self.api.post("/api/cart/items/", {"product": self.cup.pk, "quantity": 2})
        self.assertEqual(response.status_code, 200, response.data)
        item = response.data["items"][0]
        self.assertIsNone(item["variant_id"])
        self.assertIsNone(item["variant_name"])
        self.assertEqual(item["name"], "Чашка")
        self.assertEqual(item["price"], "500.00")
