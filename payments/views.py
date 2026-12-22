"""Представления платежей: webhook шлюза и страница-заглушка «оплаты».

View остаются тонкими: подпись, идемпотентность и смена статуса заказа живут в services.
"""

import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from orders.models import Order

from . import services
from .models import Payment

logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def payment_webhook(request):
    """Приём результата оплаты от «шлюза».

    csrf_exempt обязателен: запрос приходит от внешнего сервиса, а не из браузера
    покупателя, и защищён не CSRF-токеном, а подписью тела запроса.
    """
    signature = request.headers.get(services.SIGNATURE_HEADER, "")
    # ensure_ascii=False: ответы в UTF-8, как у DRF (UNICODE_JSON) — их читает и человек.
    dumps = {"json_dumps_params": {"ensure_ascii": False}}
    try:
        result = services.handle_webhook(request.body, signature)
    except services.PaymentError as error:
        logger.warning("Webhook отклонён (%s): %s", error.status, error)
        return JsonResponse({"detail": str(error)}, status=error.status, **dumps)
    return JsonResponse(result, **dumps)


@login_required
def gateway(request, pk):
    """Страница-заглушка платёжного шлюза: «Оплатить» или «Отменить».

    Заказ открывается только его покупателю: чужой заказ даёт 404, как и в кабинете.
    """
    order = get_object_or_404(Order, pk=pk, user=request.user)
    if not order.can_be_paid_by_customer:
        messages.info(request, "Заказ уже не ожидает оплаты.")
        return redirect(order)
    context = {
        "order": order,
        "methods": Payment.Method.choices,
        # Готовые подписанные тела: в браузер уходит результат, а не секрет шлюза.
        "attempts_json": json.dumps(services.build_gateway_attempts(order)),
    }
    return render(request, "payments/gateway.html", context)
