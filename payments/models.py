"""Платежи по заказам: попытки оплаты через имитацию платёжного шлюза (доработка №8)."""

from django.db import models
from django.db.models import Q
from django.utils import timezone


class Payment(models.Model):
    """Попытка оплаты заказа.

    Строка появляется только из сервиса платежей — по подписанному webhook'у шлюза,
    поэтому вручную платёж создать неоткуда. external_id — идентификатор платежа на
    стороне шлюза: уникальность этого поля и есть техническая гарантия идемпотентности
    повторных webhook'ов, причём на уровне базы, а не только в коде обработчика.
    """

    class Method(models.TextChoices):
        CARD = "card", "Банковская карта"
        SBP = "sbp", "СБП"

    class Status(models.TextChoices):
        PENDING = "pending", "Ожидает результата"
        SUCCEEDED = "succeeded", "Успешно"
        FAILED = "failed", "Отклонён"

    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name="Заказ",
    )
    amount = models.DecimalField("Сумма", max_digits=12, decimal_places=2)
    method = models.CharField(
        "Способ оплаты", max_length=20, choices=Method.choices, default=Method.CARD
    )
    status = models.CharField(
        "Статус", max_length=20, choices=Status.choices, default=Status.PENDING
    )
    external_id = models.CharField(
        "Идентификатор платежа в шлюзе",
        max_length=64,
        unique=True,
        help_text="Значение payment_id из webhook'а: по нему отсекаются повторы",
    )
    payload = models.JSONField("Тело webhook'а", default=dict, blank=True, editable=False)
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    paid_at = models.DateTimeField("Оплачен", null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "платёж"
        verbose_name_plural = "платежи"
        constraints = [
            # Платёж на ноль или отрицательную сумму — ошибка расчёта, а не оплата.
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
        ]
        indexes = [
            # Карточка заказа и панель менеджера спрашивают «есть ли у заказа успешный
            # платёж»: составной индекс закрывает и этот вопрос, и выборку платежей заказа.
            models.Index(fields=["order", "status"], name="payment_order_status_idx"),
        ]

    def __str__(self):
        return f"Платёж {self.external_id} по заказу №{self.order_id}"

    def finish(self, status, *, when=None):
        """Фиксирует итог попытки: из «Ожидает результата» в «Успешно» или «Отклонён».

        Обратный переход запрещён: итог платежа — это факт, а не редактируемое поле.
        """
        if self.status != self.Status.PENDING:
            raise ValueError(f"Платёж {self.external_id} уже завершён: {self.status}")
        if status not in (self.Status.SUCCEEDED, self.Status.FAILED):
            raise ValueError(f"Недопустимый итог платежа: {status}")
        self.status = status
        self.paid_at = (when or timezone.now()) if status == self.Status.SUCCEEDED else None
        self.save(update_fields=["status", "paid_at"])
        return self
