"""Письма о заказе не должны ронять оформление, даже если SMTP недоступен."""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from orders.models import Order
from orders.notifications import send_order_placed

User = get_user_model()


class NotificationFailureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("buyer", password="pass12345")
        cls.order = Order.objects.create(
            user=cls.user,
            full_name="Покупатель Тестовый",
            phone="+7 913 000-00-00",
            email="buyer@example.com",
            subtotal=Decimal("1000"),
            total=Decimal("1000"),
        )

    def test_smtp_failure_is_logged_and_does_not_break_the_flow(self):
        with patch("orders.notifications.send_mail", side_effect=OSError("SMTP недоступен")):
            with self.assertLogs("orders.notifications", level="ERROR") as captured:
                # Функция вызывается из transaction.on_commit: исключение здесь
                # сломало бы уже оформленный заказ.
                send_order_placed(self.order.pk)

        self.assertTrue(
            any("Не удалось отправить письмо" in message for message in captured.output),
            f"в логе нет сообщения об ошибке отправки: {captured.output}",
        )
