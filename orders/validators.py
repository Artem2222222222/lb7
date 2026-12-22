"""Общие валидаторы заказов.

Нормализация телефона живёт в одном месте: HTML-форма и сериализатор API
должны приводить номер к одному виду, иначе правила разъедутся.
"""

import re

from django.core.exceptions import ValidationError

PHONE_ERROR = "Введите российский номер телефона, например +7 913 123-45-67."


def normalize_phone(value):
    """Приводит российский номер к виду +7XXXXXXXXXX: «8 (913) 123-45-67» → «+79131234567»."""
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits[0] in "78":
        return "+7" + digits[1:]
    if len(digits) == 10 and digits[0] == "9":
        return "+7" + digits
    raise ValidationError(PHONE_ERROR)
