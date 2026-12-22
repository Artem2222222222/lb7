from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Cart(models.Model):
    """Корзина. У пользователя одна корзина, у гостя — корзина, id которой хранится в сессии."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="cart",
        verbose_name="Покупатель",
    )
    created_at = models.DateTimeField("Создана", auto_now_add=True)
    updated_at = models.DateTimeField("Изменена", auto_now=True)

    class Meta:
        verbose_name = "корзина"
        verbose_name_plural = "корзины"

    def __str__(self):
        return f"Корзина #{self.pk} ({self.user or 'гость'})"

    @property
    def total(self):
        return sum((item.total for item in self.items.all()), start=0)

    @property
    def count(self):
        return sum(item.quantity for item in self.items.all())


class CartItem(models.Model):
    """Позиция корзины. У товара с вариантами позиция привязана к варианту.

    variant = NULL — товар без вариантов: так корзина лабы №6 продолжает работать
    без единого изменения. Если у товара есть варианты, вариант обязателен.
    """

    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    variant = models.ForeignKey(
        "catalog.ProductVariant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Вариант",
    )
    quantity = models.PositiveIntegerField("Количество", default=1)

    class Meta:
        ordering = ["pk"]
        constraints = [
            # Две частичные проверки вместо одной: в Postgres NULL не равен NULL,
            # поэтому общий UniqueConstraint перестал бы ловить повтор товара без варианта.
            models.UniqueConstraint(
                fields=["cart", "product"],
                condition=Q(variant__isnull=True),
                name="one_line_per_product",
            ),
            models.UniqueConstraint(
                fields=["cart", "variant"],
                condition=Q(variant__isnull=False),
                name="one_line_per_variant",
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="cart_quantity_positive"),
        ]

    def __str__(self):
        name = f"{self.product} ({self.variant.name})" if self.variant_id else str(self.product)
        return f"{name} × {self.quantity}"

    def clean(self):
        # Вариант обязан принадлежать тому же товару: иначе строка корзины противоречива.
        if self.variant_id and self.variant.product_id != self.product_id:
            raise ValidationError({"variant": "Вариант относится к другому товару."})

    @property
    def unit_price(self):
        """Цена за штуку: у варианта своя цена, у товара без вариантов — его собственная."""
        return self.variant.price if self.variant_id else self.product.price

    @property
    def available_stock(self):
        return self.variant.stock if self.variant_id else self.product.stock

    @property
    def total(self):
        return self.unit_price * self.quantity
