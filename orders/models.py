from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone


class PromoCode(models.Model):
    """Промокод: процент скидки, срок действия и лимит использований."""

    code = models.CharField("Код", max_length=30, unique=True)
    discount_percent = models.PositiveSmallIntegerField(
        "Скидка, %", validators=[MinValueValidator(1), MaxValueValidator(90)]
    )
    valid_from = models.DateTimeField("Действует с")
    valid_until = models.DateTimeField("Действует по")
    max_uses = models.PositiveIntegerField(
        "Лимит использований", null=True, blank=True, help_text="Пусто — без ограничений"
    )
    used_count = models.PositiveIntegerField("Использован, раз", default=0, editable=False)
    is_active = models.BooleanField("Активен", default=True)

    class Meta:
        verbose_name = "промокод"
        verbose_name_plural = "промокоды"

    def __str__(self):
        return f"{self.code} (−{self.discount_percent}%)"

    def save(self, *args, **kwargs):
        # Код всегда хранится в верхнем регистре: покупатель может ввести «sale10».
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def is_valid_now(self):
        """Промокод активен, попадает в срок действия и не исчерпал лимит."""
        now = timezone.now()
        return (
            self.is_active
            and self.valid_from <= now <= self.valid_until
            and (self.max_uses is None or self.used_count < self.max_uses)
        )


class Order(models.Model):
    """Заказ покупателя. Сумма зафиксирована на момент оформления."""

    class Status(models.TextChoices):
        NEW = "new", "Новый"
        PAID = "paid", "Оплачен"
        CONFIRMED = "confirmed", "Подтверждён"
        SHIPPED = "shipped", "Передан в доставку"
        DELIVERED = "delivered", "Доставлен"
        CANCELLED = "cancelled", "Отменён"

    class Delivery(models.TextChoices):
        PICKUP = "pickup", "Самовывоз"
        COURIER = "courier", "Курьер"

    # Из какого статуса в какие можно перейти.
    # Оплата (доработка №8) встроена в цепочку new → paid → confirmed: подтвердить
    # заказ можно только после успешного платежа. Оплаченный заказ покупатель уже
    # не отменяет — отмена оплаченного заказа это возврат денег, а его делает
    # менеджер (Status.PAID → Status.CANCELLED).
    TRANSITIONS = {
        Status.NEW: {Status.PAID, Status.CANCELLED},
        Status.PAID: {Status.CONFIRMED, Status.CANCELLED},
        Status.CONFIRMED: {Status.SHIPPED, Status.CANCELLED},
        Status.SHIPPED: {Status.DELIVERED},
        Status.DELIVERED: set(),
        Status.CANCELLED: set(),
    }

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Покупатель",
    )
    status = models.CharField(
        "Статус", max_length=20, choices=Status.choices, default=Status.NEW, db_index=True
    )
    full_name = models.CharField("Получатель", max_length=200)
    phone = models.CharField("Телефон", max_length=20)
    email = models.EmailField("Email")
    delivery_method = models.CharField(
        "Доставка", max_length=20, choices=Delivery.choices, default=Delivery.PICKUP
    )
    address = models.CharField("Адрес доставки", max_length=300, blank=True)
    comment = models.TextField("Комментарий", blank=True)
    promo_code = models.ForeignKey(
        PromoCode,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="Промокод",
    )
    subtotal = models.DecimalField("Сумма товаров", max_digits=12, decimal_places=2)
    discount = models.DecimalField("Скидка", max_digits=12, decimal_places=2, default=0)
    delivery_cost = models.DecimalField("Доставка", max_digits=10, decimal_places=2, default=0)
    total = models.DecimalField("Итого", max_digits=12, decimal_places=2)
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    updated_at = models.DateTimeField("Изменён", auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "заказ"
        verbose_name_plural = "заказы"
        constraints = [
            # «Курьер ⇒ адрес заполнен»: заказ с доставкой курьером без адреса невозможен.
            models.CheckConstraint(
                condition=~Q(delivery_method="courier") | ~Q(address=""),
                name="courier_order_has_address",
            ),
        ]

    def __str__(self):
        return f"Заказ №{self.pk}"

    def get_absolute_url(self):
        return reverse("orders:detail", args=[self.pk])

    def can_change_to(self, status):
        """Разрешён ли переход из текущего статуса в status."""
        return status in self.TRANSITIONS[self.status]

    @property
    def can_be_cancelled_by_customer(self):
        # Покупатель отменяет заказ только пока менеджер его не подтвердил.
        # Оплаченный заказ сюда не попадает: возврат денег — операция менеджера.
        return self.status == self.Status.NEW

    @property
    def can_be_paid_by_customer(self):
        """Оплатить можно только заказ, который ещё не оплачен и не отменён."""
        return self.status == self.Status.NEW


class OrderItem(models.Model):
    """Позиция заказа: имя и цена сохраняются снимком, а не ссылкой на каталог.

    Вариант (доработка №3) запоминается и ссылкой, и снимком названия: ссылка нужна,
    чтобы вернуть остаток именно варианту, а снимок — чтобы заказ читался, даже если
    вариант переименовали или сняли с продажи.
    """

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="order_items"
    )
    variant = models.ForeignKey(
        "catalog.ProductVariant",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="order_items",
        verbose_name="Вариант",
    )
    product_name = models.CharField("Товар", max_length=200)
    variant_name = models.CharField("Вариант товара", max_length=100, blank=True)
    price = models.DecimalField("Цена", max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField("Количество")

    class Meta:
        verbose_name = "позиция заказа"
        verbose_name_plural = "позиции заказа"

    def __str__(self):
        if self.variant_name:
            return f"{self.product_name} ({self.variant_name}) × {self.quantity}"
        return f"{self.product_name} × {self.quantity}"

    @property
    def total(self):
        return self.price * self.quantity


class OrderStatusLog(models.Model):
    """Журнал статусов: кто, когда и почему изменил статус заказа."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="history")
    from_status = models.CharField("Был", max_length=20, choices=Order.Status.choices, blank=True)
    to_status = models.CharField("Стал", max_length=20, choices=Order.Status.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
        verbose_name="Кто изменил",
    )
    comment = models.CharField("Комментарий", max_length=300, blank=True)
    created_at = models.DateTimeField("Когда", auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "смена статуса"
        verbose_name_plural = "история статусов"

    def __str__(self):
        return f"{self.order}: {self.from_status or '—'} → {self.to_status}"
