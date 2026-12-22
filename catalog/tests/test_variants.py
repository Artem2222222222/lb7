"""Тесты вариантов товара (доработка №3): модель, витрина, фильтр, API, админка, seed."""

from decimal import Decimal
from io import StringIO

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from catalog.admin import ProductAdmin, ProductVariantInline
from catalog.models import Category, Product, ProductVariant

User = get_user_model()


class VariantTestCase(TestCase):
    """Общие данные: футболка с двумя вариантами и книга без вариантов."""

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
            product=cls.tshirt,
            name="S, чёрная",
            sku="TS-1-S",
            price=Decimal("1000"),
            stock=2,
        )
        cls.large = ProductVariant.objects.create(
            product=cls.tshirt,
            name="L, чёрная",
            sku="TS-1-L",
            price=Decimal("1200"),
            stock=5,
            position=2,
        )
        cls.book = Product.objects.create(
            category=cls.category,
            name="Книга",
            slug="book",
            sku="BK-1",
            price=Decimal("500"),
            stock=4,
        )

    def setUp(self):
        # setUpTestData выполняется один раз на класс: остатки в памяти устаревают.
        self.tshirt.refresh_from_db()
        self.small.refresh_from_db()
        self.large.refresh_from_db()


class VariantConstraintTests(VariantTestCase):
    def test_variant_sku_is_unique(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(
                product=self.tshirt, name="Дубликат", sku="TS-1-S", price=Decimal("10")
            )

    def test_variant_names_are_unique_inside_one_product(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(
                product=self.tshirt, name="S, чёрная", sku="TS-1-X", price=Decimal("10")
            )

    def test_variant_price_must_be_positive(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(
                product=self.tshirt, name="Бесплатная", sku="TS-1-ZERO", price=Decimal("0")
            )


class ProductAvailabilityTests(VariantTestCase):
    def test_product_with_variants_uses_variant_stock(self):
        # Собственный остаток товара равен нулю, но продавать есть что: 2 + 5.
        self.assertTrue(self.tshirt.has_variants)
        self.assertEqual(self.tshirt.available_stock, 7)
        self.assertTrue(self.tshirt.in_stock)

    def test_product_without_variants_keeps_its_own_stock(self):
        self.assertFalse(self.book.has_variants)
        self.assertEqual(self.book.available_stock, 4)
        self.assertTrue(self.book.in_stock)

    def test_only_inactive_variants_leave_nothing_to_sell(self):
        ProductVariant.objects.update(is_active=False)
        self.tshirt.refresh_from_db()
        self.assertTrue(self.tshirt.has_variants)
        self.assertEqual(self.tshirt.available_stock, 0)
        self.assertFalse(self.tshirt.in_stock)


class VariantStorefrontTests(VariantTestCase):
    def test_detail_page_offers_a_choice_of_variants(self):
        response = self.client.get(self.tshirt.get_absolute_url())
        self.assertContains(response, "S, чёрная")
        self.assertContains(response, "L, чёрная")
        self.assertContains(response, 'name="variant"')
        # Цена на карточке — «от» самого дешёвого варианта.
        self.assertContains(response, "от ")
        self.assertEqual(response.context["product"].variants_price_min, Decimal("1000"))

    def test_list_card_marks_products_with_variants(self):
        response = self.client.get(reverse("catalog:product_list"))
        self.assertContains(response, "2 вар.")

    def test_in_stock_filter_uses_variant_stock(self):
        response = self.client.get(reverse("catalog:product_list"), {"in_stock": "true"})
        products = list(response.context["products"])
        self.assertIn(self.tshirt, products)
        self.assertIn(self.book, products)

    def test_in_stock_filter_hides_product_whose_variants_are_sold_out(self):
        ProductVariant.objects.update(stock=0)
        response = self.client.get(reverse("catalog:product_list"), {"in_stock": "true"})
        products = list(response.context["products"])
        self.assertNotIn(self.tshirt, products)
        self.assertIn(self.book, products)


class VariantApiTests(VariantTestCase):
    def test_api_returns_active_variants_of_a_product(self):
        self.large.is_active = False
        self.large.save(update_fields=["is_active"])

        data = APIClient().get(f"/api/catalog/products/{self.tshirt.slug}/").data

        self.assertTrue(data["has_variants"])
        self.assertEqual(data["available_stock"], 2)
        self.assertEqual([variant["sku"] for variant in data["variants"]], ["TS-1-S"])
        self.assertEqual(data["variants"][0]["price"], "1000.00")

    def test_api_keeps_stock_field_for_products_without_variants(self):
        data = APIClient().get(f"/api/catalog/products/{self.book.slug}/").data
        self.assertEqual(data["variants"], [])
        self.assertFalse(data["has_variants"])
        self.assertEqual(data["stock"], 4)
        self.assertEqual(data["available_stock"], 4)


class VariantAdminTests(TestCase):
    def test_variants_are_edited_inline_on_the_product_page(self):
        self.assertIn(ProductVariantInline, ProductAdmin.inlines)

    def test_variant_admin_lists_own_price_and_stock(self):
        model_admin = admin.site._registry[ProductVariant]
        for field in ("sku", "price", "stock", "is_active"):
            self.assertIn(field, model_admin.list_display)


class VariantAdminInlineTests(VariantTestCase):
    """Приёмка «варианты редактируются в админке inline» — глазами менеджера магазина."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.manager = User.objects.create_user("manager", password="pass12345", is_staff=True)
        call_command("setup_groups", stdout=StringIO())
        cls.manager.groups.add(Group.objects.get(name="Менеджеры магазина"))

    def test_manager_sees_and_edits_variants_on_the_product_page(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("admin:catalog_product_change", args=[self.tshirt.pk]))
        self.assertEqual(response.status_code, 200)
        # Форма inline-набора отрисована: есть управляющая форма и строка варианта.
        self.assertContains(response, "variants-TOTAL_FORMS")
        self.assertContains(response, "S, чёрная")
        self.assertContains(response, "TS-1-S")

    def test_manager_cannot_delete_a_variant_from_the_card(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("admin:catalog_product_change", args=[self.tshirt.pk]))
        self.assertNotContains(response, "variants-0-DELETE")

    def test_unsaved_variant_cannot_be_added_without_product_change_right(self):
        staff = User.objects.create_user("staff", password="pass12345", is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(reverse("admin:catalog_product_change", args=[self.tshirt.pk]))
        # Без catalog.change_product менеджерская страница товара закрыта целиком.
        self.assertEqual(response.status_code, 403)


class SeedCatalogVariantsTests(TestCase):
    def test_seed_creates_variants_for_part_of_the_catalog(self):
        call_command("seed_catalog", stdout=StringIO())

        laptop = Product.objects.get(sku="NB-001")
        self.assertEqual(laptop.variants.count(), 2)
        variant = laptop.variants.get(sku="NB-001-2")
        self.assertEqual(variant.price, Decimal("84990"))
        self.assertEqual(variant.stock, 3)
        self.assertGreaterEqual(
            Product.objects.filter(variants__isnull=False).distinct().count(), 5
        )
        # Товар без вариантов остаётся обычным товаром.
        self.assertFalse(Product.objects.get(sku="NB-002").has_variants)

    def test_seed_command_is_idempotent(self):
        call_command("seed_catalog", stdout=StringIO())
        before = ProductVariant.objects.count()
        call_command("seed_catalog", stdout=StringIO())
        self.assertEqual(ProductVariant.objects.count(), before)
