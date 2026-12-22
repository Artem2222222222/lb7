"""Сервис платежей: подпись webhook'ов и применение результата оплаты.

Шлюз в этой лабораторной — заглушка, но контракт у него настоящий: тело запроса
подписывается HMAC-SHA256 секретом из переменной окружения PAYMENT_SECRET, а наш
webhook обязан проверить подпись до любых изменений в базе.
"""

import hashlib
import hmac
import json
import logging
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.conf import settings
from django.db import transaction

from orders.models import Order
from orders.services import mark_paid

from .models import Payment

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Payment-Signature"
EVENT_SUCCEEDED = "payment.succeeded"
EVENT_FAILED = "payment.failed"
EVENTS = (EVENT_SUCCEEDED, EVENT_FAILED)


class PaymentError(Exception):
    """Webhook нельзя применить. status — HTTP-код, который получит шлюз."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def sign_payload(body):
    """HMAC-SHA256 от тела запроса в hex. Строка кодируется в UTF-8.

    Принимаются и байты, и строка: шлюз и webhook должны подписывать одни и те же
    байты, поэтому кодирование задано в одном месте.
    """
    if isinstance(body, str):
        body = body.encode()
    return hmac.new(settings.PAYMENT_SECRET.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(body, signature):
    """Проверяет подпись. Сравнение — в постоянном времени, иначе секрет утекает по таймингу."""
    if not signature or not signature.isascii():
        return False
    return hmac.compare_digest(sign_payload(body), signature.strip().lower())


def _webhook_body(order, *, method, event):
    """Тело запроса «шлюза».

    Ключи сортируются, разделители фиксированы: подпись считается по байтам, поэтому
    тело должно собираться одинаково у шлюза, в тестах и в ручных проверках.
    """
    payload = {
        "event": event,
        "payment_id": f"gw-{uuid4().hex}",
        "order_id": order.pk,
        "amount": str(order.total),
        "method": method,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def build_gateway_attempts(order):
    """Подписанные тела для кнопок страницы-заглушки. Ключ — «способ:решение».

    Подпись считается здесь, на сервере: секрет шлюза не должен попадать в браузер,
    а страница получает уже готовые пары «тело + подпись» и только отправляет их.
    """
    attempts = {}
    for method in Payment.Method.values:
        for decision, event in (("success", EVENT_SUCCEEDED), ("fail", EVENT_FAILED)):
            body = _webhook_body(order, method=method, event=event)
            attempts[f"{method}:{decision}"] = {
                "body": body,
                "signature": sign_payload(body),
            }
    return attempts


def handle_webhook(body, signature):
    """Полный разбор webhook'а: подпись, JSON, поля, применение результата.

    Возвращает тело ответа шлюзу; отказ — PaymentError с нужным HTTP-кодом.
    """
    if not verify_signature(body, signature):
        # Ни одной записи в базу: неподписанный запрос не должен оставлять следов.
        raise PaymentError("Неверная подпись запроса.", status=403)
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise PaymentError("Тело запроса не является корректным JSON.") from error
    if not isinstance(payload, dict):
        raise PaymentError("Тело запроса должно быть JSON-объектом.")
    return process_webhook(payload)


@transaction.atomic
def process_webhook(payload):
    """Записывает попытку оплаты и переводит заказ в «Оплачен», если платёж успешен."""
    event = payload.get("event")
    if event not in EVENTS:
        raise PaymentError(f"Неизвестный тип события: {event!r}.")

    external_id = str(payload.get("payment_id") or "").strip()
    if not external_id or len(external_id) > 64:
        raise PaymentError("Поле payment_id обязательно и не длиннее 64 символов.")

    try:
        order_id = int(payload["order_id"])
    except (KeyError, TypeError, ValueError) as error:
        raise PaymentError("Поле order_id обязательно и должно быть целым числом.") from error

    method = payload.get("method")
    if method not in Payment.Method.values:
        raise PaymentError(f"Неизвестный способ оплаты: {method!r}.")

    try:
        amount = Decimal(str(payload.get("amount")))
    except (InvalidOperation, TypeError) as error:
        raise PaymentError("Поле amount обязательно и должно быть числом.") from error

    # Заказ блокируем до конца транзакции: параллельный webhook не должен увидеть
    # его в старом статусе и попытаться оплатить второй раз.
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    if order is None:
        raise PaymentError(f"Заказ №{order_id} не найден.", status=404)

    # Идемпотентность: тот же payment_id — это повтор того же события, а не новая оплата.
    existing = Payment.objects.filter(external_id=external_id).first()
    if existing is not None:
        if existing.order_id != order.pk:
            raise PaymentError(f"Платёж {external_id} уже привязан к другому заказу.", status=409)
        logger.info("Повторный webhook %s: заказ №%s не изменён", external_id, order.pk)
        return {
            "status": "duplicate",
            "detail": f"Платёж {external_id} уже обработан: повторный webhook ничего не меняет.",
            "payment_status": existing.status,
            "order_status": order.status,
        }

    if amount != order.total:
        raise PaymentError(
            f"Сумма платежа {amount} не совпадает с суммой заказа №{order.pk} ({order.total})."
        )

    # Правило «оплатить можно только неоплаченный заказ» берём у автомата статусов,
    # а не дублируем сравнением со Status.NEW.
    if event == EVENT_SUCCEEDED and not order.can_change_to(Order.Status.PAID):
        raise PaymentError(
            f"Заказ №{order.pk} не ожидает оплаты: статус «{order.get_status_display()}».",
            status=409,
        )

    # Попытка записывается всегда — и удачная, и отклонённая шлюзом.
    payment = Payment.objects.create(
        order=order,
        amount=amount,
        method=method,
        external_id=external_id,
        payload=payload,
    )
    if event == EVENT_FAILED:
        payment.finish(Payment.Status.FAILED)
        logger.info("Платёж %s по заказу №%s отклонён шлюзом", external_id, order.pk)
        return {
            "status": "processed",
            "detail": f"Отказ шлюза записан, заказ №{order.pk} остался неоплаченным.",
            "payment_status": payment.status,
            "order_status": order.status,
        }

    payment.finish(Payment.Status.SUCCEEDED)
    # Переход new → paid уже проверен выше по автомату, поэтому mark_paid не может отказать.
    order = mark_paid(order)
    logger.info("Платёж %s: заказ №%s оплачен", external_id, order.pk)
    return {
        "status": "processed",
        "detail": f"Платёж принят, заказ №{order.pk} переведён в «{order.get_status_display()}».",
        "payment_status": payment.status,
        "order_status": order.status,
    }
