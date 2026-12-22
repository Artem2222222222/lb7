"""Форма оформления заказа: данные покупателя плюс промокод, которого нет в модели."""

from django import forms

from .models import Order
from .services import OrderError, get_valid_promo
from .validators import normalize_phone


class CheckoutForm(forms.ModelForm):
    """Форма оформления заказа.

    Промокод — дополнительное поле: в модели хранится ссылка на промокод,
    а покупатель вводит текст. Проверка здесь нужна ради ошибки у конкретного поля,
    окончательно код проверит сервис — под блокировкой строки и в транзакции.
    """

    promo_code = forms.CharField(label="Промокод", max_length=30, required=False)

    class Meta:
        model = Order
        fields = ["full_name", "phone", "email", "delivery_method", "address", "comment"]
        widgets = {"comment": forms.Textarea(attrs={"rows": 2})}

    def clean_phone(self):
        # Метод clean_<поле> форма вызывает сама: результат заменяет значение поля,
        # а ValidationError превращается в ошибку под полем.
        return normalize_phone(self.cleaned_data["phone"])

    def clean_promo_code(self):
        code = self.cleaned_data["promo_code"].strip()
        if code:
            try:
                get_valid_promo(code)
            except OrderError as error:
                raise forms.ValidationError(str(error)) from error
        return code

    def clean(self):
        cleaned = super().clean()
        # Ограничение базы courier_order_has_address поймало бы это IntegrityError'ом,
        # но покупателю нужна понятная ошибка у поля, а не 500.
        if cleaned.get("delivery_method") == Order.Delivery.COURIER and not cleaned.get("address"):
            self.add_error("address", "Для доставки курьером укажите адрес.")
        return cleaned
