"""Сквозные тесты частей 4–5: оформление, кабинет покупателя, панель менеджера, группы.

Тесты бьют по интерфейсу (test client), а не по сервисам: проверяем права на страницы,
редиректы, скрытие кнопок и то, что смена статуса из admin идёт через сервис.
"""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cart.models import Cart
from cart.services import add_to_cart
from catalog.models import Category, Product
from orders.management.commands.setup_groups import GROUPS
from orders.models import Order, PromoCode
from orders.validators import PHONE_ERROR
from payments.models import Payment

User = get_user_model()

MANAGER_GROUP = "Менеджеры магазина"


class StorefrontTestCase(TestCase):
    """Общие данные: товар, покупатель и менеджер с правами группы."""

    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Книги", slug="books")
        cls.book = Product.objects.create(
            category=cls.category,
            name="Чистый код",
            slug="clean-code",
            sku="BK-1",
            price=Decimal("1000"),
            stock=5,
        )
        cls.user = User.objects.create_user(
            "buyer", password="pass12345", email="buyer@example.com", phone="+79130000000"
        )
        cls.manager = User.objects.create_user("manager", password="pass12345", is_staff=True)
        call_command("setup_groups", stdout=StringIO())
        cls.manager.groups.add(Group.objects.get(name=MANAGER_GROUP))

    def setUp(self):
        # setUpTestData выполняется один раз на класс: объект в памяти устаревает
        # после списания остатков в предыдущем тесте.
        self.book.refresh_from_db()

    def checkout_data(self, **overrides):
        data = {
            "full_name": "Иванова Анна",
            "phone": "+79130000000",
            "email": "buyer@example.com",
            "delivery_method": Order.Delivery.PICKUP,
            "address": "",
            "comment": "",
            "promo_code": "",
        }
        return {**data, **overrides}

    def make_order(self, *, user=None, status=Order.Status.NEW, **overrides):
        """Заказ без прохождения сервиса: для проверок доступа и интерфейса."""
        defaults = {
            "user": user or self.user,
            "status": status,
            "full_name": "Иван Петров",
            "phone": "+79130000000",
            "email": "buyer@example.com",
            "subtotal": Decimal("1000"),
            "total": Decimal("1000"),
        }
        return Order.objects.create(**{**defaults, **overrides})

    def fill_cart(self, quantity=2, user=None):
        cart = Cart.objects.filter(user=user or self.user).first()
        if cart is None:
            cart = Cart.objects.create(user=user or self.user)
        add_to_cart(cart, self.book, quantity)
        return cart

    def place_order_via_ui(self, **overrides):
        """Оформляет заказ через страницу оформления вместе с отложенными on_commit."""
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("orders:checkout"), self.checkout_data(**overrides))


class CheckoutViewTests(StorefrontTestCase):
    def test_checkout_requires_login(self):
        response = self.client.get(reverse("orders:checkout"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('orders:checkout')}")

    def test_empty_cart_redirects_to_cart_page(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("orders:checkout"))
        self.assertRedirects(response, reverse("cart:detail"))

    def test_form_is_prefilled_from_profile(self):
        self.client.force_login(self.user)
        self.fill_cart(1)
        response = self.client.get(reverse("orders:checkout"))
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(form.initial["email"], "buyer@example.com")
        self.assertEqual(form.initial["phone"], "+79130000000")

    def test_courier_without_address_shows_field_error(self):
        self.client.force_login(self.user)
        self.fill_cart(2)
        response = self.client.post(
            reverse("orders:checkout"),
            self.checkout_data(delivery_method=Order.Delivery.COURIER, address=""),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"], "address", "Для доставки курьером укажите адрес."
        )
        self.assertFalse(Order.objects.exists())

    def test_phone_is_normalized_before_saving(self):
        self.client.force_login(self.user)
        self.fill_cart(2)

        response = self.place_order_via_ui(phone="8 (913) 123-45-67")

        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        # В базе — канонический вид, а не то, что набрал покупатель.
        self.assertEqual(order.phone, "+79131234567")

    def test_invalid_phone_shows_field_error(self):
        self.client.force_login(self.user)
        self.fill_cart(2)
        response = self.client.post(
            reverse("orders:checkout"), self.checkout_data(phone="звонить после 18")
        )
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "phone", PHONE_ERROR)
        self.assertFalse(Order.objects.exists())

    def test_full_purchase_from_cart_page(self):
        self.client.force_login(self.user)
        self.client.post(reverse("cart:add", args=[self.book.pk]), {"quantity": 2})

        response = self.place_order_via_ui()

        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.total, Decimal("2000"))
        self.assertEqual(order.status, Order.Status.NEW)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 3)
        self.assertFalse(Cart.objects.get(user=self.user).items.exists())
        # Письмо уходит в transaction.on_commit — колбэки выполнены явно.
        self.assertEqual(len(mail.outbox), 1)

    def test_unknown_promo_code_shows_field_error(self):
        self.client.force_login(self.user)
        self.fill_cart(1)
        response = self.client.post(
            reverse("orders:checkout"), self.checkout_data(promo_code="NOSUCH")
        )
        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"],
            "promo_code",
            "Промокод не найден или больше не действует.",
        )

    def test_promo_code_discount_is_applied(self):
        now = timezone.now()
        PromoCode.objects.create(
            code="student10",
            discount_percent=10,
            valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=1),
        )
        self.client.force_login(self.user)
        self.fill_cart(2)

        response = self.place_order_via_ui(promo_code="student10")

        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.discount, Decimal("200.00"))
        self.assertEqual(order.total, Decimal("1800.00"))
        self.assertEqual(PromoCode.objects.get().used_count, 1)

    def test_service_error_is_shown_above_the_form(self):
        self.client.force_login(self.user)
        self.fill_cart(2)
        # Пока покупатель заполнял форму, товар раскупили.
        Product.objects.filter(pk=self.book.pk).update(stock=1)
        response = self.client.post(reverse("orders:checkout"), self.checkout_data())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "осталось только 1 шт.")
        self.assertFalse(Order.objects.exists())


class CustomerAccountTests(StorefrontTestCase):
    def test_account_requires_login(self):
        response = self.client.get(reverse("orders:list"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('orders:list')}")

    def test_account_lists_only_own_orders(self):
        mine = self.make_order(user=self.user)
        self.make_order(user=self.manager)
        self.client.force_login(self.user)
        response = self.client.get(reverse("orders:list"))
        self.assertEqual(list(response.context["orders"]), [mine])

    def test_foreign_order_is_404_not_403(self):
        foreign = self.make_order(user=self.manager)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(foreign.get_absolute_url()).status_code, 404)

    def test_order_detail_shows_history_and_cancel_button(self):
        order = self.make_order(user=self.user)
        self.client.force_login(self.user)
        response = self.client.get(order.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Отменить заказ")

    def test_pay_link_is_shown_only_while_the_order_waits_for_payment(self):
        order = self.make_order(user=self.user)
        self.client.force_login(self.user)

        response = self.client.get(order.get_absolute_url())
        self.assertContains(response, reverse("payments:gateway", args=[order.pk]))
        self.assertContains(response, "Оплатить заказ")

        paid = self.make_order(user=self.user, status=Order.Status.PAID)
        response = self.client.get(paid.get_absolute_url())
        self.assertNotContains(response, reverse("payments:gateway", args=[paid.pk]))

    def test_cancel_button_is_hidden_after_confirmation(self):
        order = self.make_order(user=self.user, status=Order.Status.CONFIRMED)
        self.client.force_login(self.user)
        response = self.client.get(order.get_absolute_url())
        self.assertNotContains(response, "Отменить заказ")

    def test_cancel_button_is_hidden_for_a_paid_order(self):
        order = self.make_order(user=self.user, status=Order.Status.PAID)
        self.client.force_login(self.user)
        response = self.client.get(order.get_absolute_url())
        self.assertNotContains(response, "Отменить заказ")

    def test_customer_cannot_cancel_a_paid_order(self):
        order = self.make_order(user=self.user, status=Order.Status.PAID)
        self.client.force_login(self.user)

        response = self.client.post(reverse("orders:cancel", args=[order.pk]), follow=True)

        self.assertContains(response, "уже в работе")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)

    def test_customer_cancels_order_through_the_interface(self):
        self.client.force_login(self.user)
        self.fill_cart(2)
        self.place_order_via_ui()
        order = Order.objects.get()

        response = self.client.post(reverse("orders:cancel", args=[order.pk]))

        self.assertRedirects(response, order.get_absolute_url())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 5)
        # Оформление и отмена — две записи в журнале.
        self.assertEqual(order.history.count(), 2)

    def test_cancel_after_confirmation_shows_error_and_changes_nothing(self):
        order = self.make_order(user=self.user, status=Order.Status.CONFIRMED)
        self.client.force_login(self.user)
        response = self.client.post(reverse("orders:cancel", args=[order.pk]), follow=True)
        self.assertContains(response, "уже в работе")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CONFIRMED)

    def test_cancel_requires_post(self):
        order = self.make_order(user=self.user)
        self.client.force_login(self.user)
        response = self.client.get(reverse("orders:cancel", args=[order.pk]))
        self.assertEqual(response.status_code, 405)

    def test_cannot_cancel_foreign_order(self):
        foreign = self.make_order(user=self.manager)
        self.client.force_login(self.user)
        response = self.client.post(reverse("orders:cancel", args=[foreign.pk]))
        self.assertEqual(response.status_code, 404)


class ManagerPanelTests(StorefrontTestCase):
    def test_setup_groups_creates_group_with_expected_permissions(self):
        group = Group.objects.get(name=MANAGER_GROUP)
        codes = {
            f"{app}.{code}"
            for app, code in group.permissions.values_list("content_type__app_label", "codename")
        }
        self.assertEqual(codes, set(GROUPS[MANAGER_GROUP]))

    def test_setup_groups_is_idempotent(self):
        out = StringIO()
        call_command("setup_groups", stdout=out)
        self.assertIn("Менеджеры магазина: прав 13", out.getvalue())
        self.assertEqual(Group.objects.filter(name=MANAGER_GROUP).count(), 1)
        self.assertEqual(Group.objects.get(name=MANAGER_GROUP).permissions.count(), 13)

    def test_manager_permissions_are_exactly_what_the_case_requires(self):
        self.assertTrue(self.manager.has_perm("orders.change_order"))
        self.assertFalse(self.manager.has_perm("orders.delete_order"))
        self.assertFalse(self.manager.has_perm("employees.view_employee"))
        self.assertFalse(self.manager.has_perm("auth.view_user"))
        self.assertFalse(self.manager.has_perm("cart.view_cart"))
        # Платежи менеджер только смотрит: их создаёт шлюз.
        self.assertTrue(self.manager.has_perm("payments.view_payment"))
        self.assertFalse(self.manager.has_perm("payments.change_payment"))

    def test_anonymous_is_redirected_from_manager_panel(self):
        response = self.client.get(reverse("admin:orders_order_changelist"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])

    def test_customer_is_redirected_from_manager_panel(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("admin:orders_order_changelist"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])

    def test_staff_without_the_group_gets_403(self):
        staff = User.objects.create_user("staff", password="pass12345", is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(reverse("admin:orders_order_changelist"))
        self.assertEqual(response.status_code, 403)

    def test_manager_opens_changelist_but_not_employees_or_users(self):
        changelist = reverse("admin:orders_order_changelist")
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(changelist).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("admin:employees_employee_changelist")).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("admin:accounts_user_changelist")).status_code, 403
        )

    def test_manager_confirms_order_through_admin_action(self):
        # Подтвердить можно только оплаченный заказ (доработка №8).
        order = self.make_order(user=self.user, status=Order.Status.PAID)
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("admin:orders_order_changelist"),
            {"action": "mark_confirmed", "_selected_action": [str(order.pk)]},
            follow=True,
        )

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CONFIRMED)
        log = order.history.get()
        self.assertEqual(log.changed_by, self.manager)
        self.assertEqual(log.comment, "Через панель менеджера")
        self.assertContains(response, "Обновлено заказов: 1")

    def test_manager_cancels_a_paid_order_through_admin_action(self):
        order = self.make_order(user=self.user, status=Order.Status.PAID)
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("admin:orders_order_changelist"),
            {"action": "mark_cancelled", "_selected_action": [str(order.pk)]},
            follow=True,
        )

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertContains(response, "Обновлено заказов: 1")

    def test_manager_sees_payment_details_on_the_order_page(self):
        order = self.make_order(user=self.user, status=Order.Status.PAID)
        Payment.objects.create(
            order=order,
            amount=Decimal("1000"),
            external_id="gw-admin-1",
            status=Payment.Status.SUCCEEDED,
        )
        self.client.force_login(self.manager)

        response = self.client.get(reverse("admin:orders_order_change", args=[order.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Платежи")
        self.assertContains(response, "gw-admin-1")

    def test_manager_changelist_marks_a_paid_order(self):
        order = self.make_order(user=self.user, status=Order.Status.PAID)
        Payment.objects.create(
            order=order,
            amount=Decimal("1000"),
            external_id="gw-admin-2",
            status=Payment.Status.SUCCEEDED,
        )
        self.client.force_login(self.manager)

        response = self.client.get(reverse("admin:orders_order_changelist"))

        self.assertContains(response, "Оплачен")
        self.assertContains(response, "icon-yes.svg")

    def test_manager_cannot_jump_over_a_status(self):
        order = self.make_order(user=self.user)
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("admin:orders_order_changelist"),
            {"action": "mark_delivered", "_selected_action": [str(order.pk)]},
            follow=True,
        )

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertContains(response, "нельзя перейти")
        self.assertFalse(order.history.exists())

    def test_manager_cannot_delete_order(self):
        order = self.make_order(user=self.user)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("admin:orders_order_delete", args=[order.pk]))
        self.assertEqual(response.status_code, 403)

    def test_status_and_totals_are_readonly_in_the_order_form(self):
        order = self.make_order(user=self.user)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("admin:orders_order_change", args=[order.pk]))
        self.assertEqual(response.status_code, 200)
        fields = response.context["adminform"].form.fields
        for name in ("status", "subtotal", "discount", "delivery_cost", "total", "promo_code"):
            self.assertNotIn(name, fields, f"поле {name} должно быть только для чтения")


class StorefrontLinkTests(StorefrontTestCase):
    def test_cart_page_links_to_checkout(self):
        self.client.force_login(self.user)
        self.fill_cart(1)
        response = self.client.get(reverse("cart:detail"))
        self.assertContains(response, reverse("orders:checkout"))

    def test_product_page_has_add_to_cart_button(self):
        response = self.client.get(self.book.get_absolute_url())
        self.assertContains(response, "В корзину")
        self.assertContains(response, reverse("cart:add", args=[self.book.pk]))

    def test_nav_shows_account_link_to_customer(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("catalog:product_list"))
        self.assertContains(response, reverse("orders:list"))
        self.assertNotContains(response, "Панель менеджера")

    def test_nav_shows_manager_panel_to_manager(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("catalog:product_list"))
        self.assertContains(response, "Панель менеджера")
        self.assertContains(response, reverse("admin:orders_order_changelist"))
