"""Тесты нормализации телефона: один и тот же номер в любом виде — один результат."""

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from orders.validators import PHONE_ERROR, normalize_phone


class NormalizePhoneTests(SimpleTestCase):
    """SimpleTestCase: база данных функции не нужна, тесты идут мгновенно."""

    def test_different_formats_give_one_result(self):
        for raw in [
            "+7 913 123-45-67",
            "8 (913) 123-45-67",
            "89131234567",
            "9131234567",
            "+79131234567",
            "8-913-123-45-67",
            " 8 913 123 45 67 ",
            "тел. +7 (913) 123-45-67",
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_phone(raw), "+79131234567")

    def test_ten_digit_mobile_gets_country_code(self):
        self.assertEqual(normalize_phone("9135551234"), "+79135551234")
        self.assertEqual(normalize_phone("8 913 555-12-34"), "+79135551234")

    def test_garbage_is_rejected(self):
        for raw in [
            "123",
            "+1 202 555 0100",
            "телефон",
            "",
            "звонить после 18",
            "+7 913 123-45",
            "8913123456789",
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValidationError):
                normalize_phone(raw)

    def test_error_message_explains_the_expected_format(self):
        with self.assertRaises(ValidationError) as captured:
            normalize_phone("123")
        self.assertEqual(captured.exception.messages, [PHONE_ERROR])
        self.assertIn("+7 913 123-45-67", str(captured.exception))
