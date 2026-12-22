"""Тесты webhook'а платёжного шлюза (доработка №8): подпись, идемпотентность, статусы."""

from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.core import mail
from django.db import IntegrityError, transaction

from orders.models import Order, OrderStatusLog
from payments.models import Payment
from payments.services import sign_payload, verify_signature

from .base import PaymentTestCase
from .helpers import post_raw, post_webhook, webhook_body, webhook_payload


class SignatureTests(PaymentTestCase):
    def test_valid_signature_marks_the_order_paid(self):
        order = self.make_order()

        with self.captureOnCommitCallbacks(execute=True):
            response = post_webhook(self.client, webhook_payload(order))

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["order_status"], Order.Status.PAID)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        payment = Payment.objects.get()
        self.assertEqual(payment.external_id, "gw-test-1")
        self.assertEqual(payment.status, Payment.Status.SUCCEEDED)
        self.assertEqual(payment.amount, Decimal("1000.00"))
        self.assertEqual(payment.method, Payment.Method.CARD)
        self.assertIsNotNone(payment.paid_at)
        self.assertEqual(payment.payload["order_id"], order.pk)

        log = order.history.get()
        self.assertEqual(log.to_status, Order.Status.PAID)
        # Инициатор — шлюз, а не человек: у записи журнала нет пользователя.
        self.assertIsNone(log.changed_by)
        # Письмо о новом статусе уходит после COMMIT.
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Оплачен", mail.outbox[0].body)

    def test_wrong_signature_returns_403_and_changes_nothing(self):
        order = self.make_order()

        response = post_webhook(self.client, webhook_payload(order), signature="0" * 64)

        self.assertEqual(response.status_code, 403, response.json())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertFalse(OrderStatusLog.objects.exists())
        self.assertFalse(Payment.objects.exists())

    def test_missing_signature_returns_403(self):
        order = self.make_order()

        response = post_webhook(self.client, webhook_payload(order), signature="")

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Payment.objects.exists())

    def test_tampered_body_is_rejected(self):
        order = self.make_order()
        signature = sign_payload(webhook_body(webhook_payload(order)))
        # Подпись снята с одного тела, а отправлено другое: сумма подменена на «1.00».
        tampered = webhook_body(webhook_payload(order, amount="1.00"))
        self.assertNotEqual(tampered, webhook_body(webhook_payload(order)))

        response = post_raw(self.client, tampered, signature=signature)

        self.assertEqual(response.status_code, 403, response.json())
        self.assertFalse(Payment.objects.exists())

    def test_signature_is_tied_to_the_secret(self):
        body = '{"event":"payment.succeeded","payment_id":"gw-1"}'
        signature = sign_payload(body)

        with mock.patch.object(settings, "PAYMENT_SECRET", "another-secret"):
            self.assertFalse(verify_signature(body, signature))

        self.assertTrue(verify_signature(body, signature))


class IdempotencyTests(PaymentTestCase):
    def test_repeated_success_webhook_changes_nothing(self):
        order = self.make_order()
        payload = webhook_payload(order)

        first = post_webhook(self.client, payload)
        self.assertEqual(first.status_code, 200, first.json())
        self.assertEqual(first.json()["status"], "processed")
        paid_at = Payment.objects.get().paid_at

        second = post_webhook(self.client, payload)

        self.assertEqual(second.status_code, 200, second.json())
        self.assertEqual(second.json()["status"], "duplicate")
        # Второй платёж не создан, время оплаты и статус заказа не «дёрнулись».
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(Payment.objects.get().paid_at, paid_at)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(order.history.count(), 1)

    def test_second_payment_for_an_already_paid_order_is_refused(self):
        order = self.make_order()
        post_webhook(self.client, webhook_payload(order, payment_id="gw-1"))

        response = post_webhook(self.client, webhook_payload(order, payment_id="gw-2"))

        self.assertEqual(response.status_code, 409, response.json())
        self.assertIn("не ожидает оплаты", response.json()["detail"])
        self.assertEqual(Payment.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)

    def test_same_payment_id_for_another_order_is_a_conflict(self):
        first = self.make_order()
        second = self.make_order()
        post_webhook(self.client, webhook_payload(first, payment_id="gw-shared"))

        response = post_webhook(self.client, webhook_payload(second, payment_id="gw-shared"))

        self.assertEqual(response.status_code, 409, response.json())
        second.refresh_from_db()
        self.assertEqual(second.status, Order.Status.NEW)
        self.assertEqual(Payment.objects.count(), 1)

    def test_external_id_is_unique_in_the_database(self):
        order = self.make_order()
        Payment.objects.create(order=order, amount=Decimal("1000"), external_id="gw-1")

        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(order=order, amount=Decimal("1000"), external_id="gw-1")


class ValidationTests(PaymentTestCase):
    def test_failed_payment_is_recorded_and_the_order_stays_new(self):
        order = self.make_order()

        response = post_webhook(self.client, webhook_payload(order, event="payment.failed"))

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["payment_status"], Payment.Status.FAILED)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        payment = Payment.objects.get()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertIsNone(payment.paid_at)
        self.assertFalse(OrderStatusLog.objects.exists())

    def test_amount_mismatch_is_rejected(self):
        order = self.make_order()

        response = post_webhook(self.client, webhook_payload(order, amount="999.00"))

        self.assertEqual(response.status_code, 400, response.json())
        self.assertIn("не совпадает с суммой заказа", response.json()["detail"])
        self.assertFalse(Payment.objects.exists())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)

    def test_unknown_order_returns_404(self):
        order = self.make_order()
        payload = webhook_payload(order)
        payload["order_id"] = order.pk + 100

        response = post_webhook(self.client, payload)

        self.assertEqual(response.status_code, 404, response.json())
        self.assertFalse(Payment.objects.exists())

    def test_unknown_event_is_rejected(self):
        order = self.make_order()

        response = post_webhook(self.client, webhook_payload(order, event="payment.unknown"))

        self.assertEqual(response.status_code, 400, response.json())
        self.assertFalse(Payment.objects.exists())

    def test_unknown_method_is_rejected(self):
        order = self.make_order()

        response = post_webhook(self.client, webhook_payload(order, method="crypto"))

        self.assertEqual(response.status_code, 400, response.json())
        self.assertFalse(Payment.objects.exists())

    def test_broken_json_is_rejected(self):
        response = post_raw(self.client, "{не json")

        self.assertEqual(response.status_code, 400, response.json())

    def test_webhook_accepts_post_only(self):
        self.assertEqual(self.client.get("/payments/webhook/").status_code, 405)
