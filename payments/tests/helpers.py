"""Помощники тестов платежей: тело запроса и подписанный POST в webhook.

Тело собирается тем же способом, что и в services: подпись считается по байтам,
поэтому «как отправить» должно быть описано в одном месте.
"""

import json

from payments.services import sign_payload

WEBHOOK_URL = "/payments/webhook/"
SIGNATURE_HEADER = "HTTP_X_PAYMENT_SIGNATURE"


def webhook_body(payload):
    """JSON-тело в том же виде, в каком его подписывает шлюз."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def webhook_payload(
    order,
    *,
    event="payment.succeeded",
    payment_id="gw-test-1",
    amount=None,
    method="card",
):
    """Тело webhook'а «шлюза» по заказу. amount по умолчанию — сумма заказа."""
    return {
        "event": event,
        "payment_id": payment_id,
        "order_id": order.pk,
        "amount": str(order.total if amount is None else amount),
        "method": method,
    }


def post_raw(client, body, *, signature=None):
    """Отправляет тело как есть: так проверяются и подпись, и разбор JSON."""
    if signature is None:
        signature = sign_payload(body)
    return client.post(
        WEBHOOK_URL,
        data=body,
        content_type="application/json",
        **{SIGNATURE_HEADER: signature},
    )


def post_webhook(client, payload, *, signature=None):
    """Отправляет webhook так, как это делает шлюз: JSON-тело и подпись в заголовке."""
    return post_raw(client, webhook_body(payload), signature=signature)
