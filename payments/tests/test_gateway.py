"""Тесты страницы-заглушки «шлюза»: права, кнопки и настоящая подпись её запросов."""

import json

from django.urls import reverse

from orders.models import Order
from payments.models import Payment

from .base import PaymentTestCase
from .helpers import post_raw


class GatewayViewTests(PaymentTestCase):
    def test_gateway_requires_login(self):
        order = self.make_order()
        url = reverse("payments:gateway", args=[order.pk])

        response = self.client.get(url)

        self.assertRedirects(response, f"{reverse('login')}?next={url}")

    def test_foreign_order_is_404(self):
        order = self.make_order(user=self.manager)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("payments:gateway", args=[order.pk]))

        self.assertEqual(response.status_code, 404)

    def test_page_offers_both_buttons_and_a_working_signature(self):
        order = self.make_order()
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("payments:gateway", args=[order.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Оплатить")
        self.assertContains(response, "Отменить")
        self.assertContains(response, "Банковская карта")

        # Тело и подпись, которые страница отдаёт кнопке, webhook действительно принимает:
        # так проверяется весь путь «кнопка → подписанный POST → оплата заказа».
        attempts = json.loads(response.context["attempts_json"])
        attempt = attempts["card:success"]
        self.assertContains(response, attempt["signature"])

        answer = post_raw(self.client, attempt["body"], signature=attempt["signature"])

        self.assertEqual(answer.status_code, 200, answer.json())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        payment = Payment.objects.get()
        self.assertEqual(payment.external_id, json.loads(attempt["body"])["payment_id"])
        self.assertEqual(payment.status, Payment.Status.SUCCEEDED)

    def test_cancel_button_records_a_failed_attempt(self):
        order = self.make_order()
        self.client.force_login(self.buyer)
        response = self.client.get(reverse("payments:gateway", args=[order.pk]))

        attempt = json.loads(response.context["attempts_json"])["sbp:fail"]
        answer = post_raw(self.client, attempt["body"], signature=attempt["signature"])

        self.assertEqual(answer.status_code, 200, answer.json())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        payment = Payment.objects.get()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertEqual(payment.method, Payment.Method.SBP)

    def test_already_paid_order_is_redirected_to_its_card(self):
        order = self.make_order(status=Order.Status.PAID)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("payments:gateway", args=[order.pk]))

        self.assertRedirects(response, order.get_absolute_url())
        self.assertFalse(Payment.objects.exists())

    def test_repeated_click_on_pay_is_idempotent(self):
        order = self.make_order()
        self.client.force_login(self.buyer)
        response = self.client.get(reverse("payments:gateway", args=[order.pk]))
        attempt = json.loads(response.context["attempts_json"])["card:success"]

        first = post_raw(self.client, attempt["body"], signature=attempt["signature"])
        second = post_raw(self.client, attempt["body"], signature=attempt["signature"])

        self.assertEqual(first.status_code, 200, first.json())
        self.assertEqual(second.json()["status"], "duplicate")
        self.assertEqual(Payment.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
