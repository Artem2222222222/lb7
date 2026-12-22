from django.apps import AppConfig


class CartConfig(AppConfig):
    name = "cart"
    verbose_name = "Корзина"

    def ready(self):
        # Сигналы подключаются при старте приложения, иначе @receiver не сработает.
        from . import signals  # noqa: F401
