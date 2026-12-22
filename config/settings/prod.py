from .base import *  # noqa: F401,F403

DEBUG = False

# Список доменов обязателен: без переменной настройки упадут с ImproperlyConfigured.
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# Django стоит за nginx: HTTPS терминируется на прокси.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
# healthcheck ходит внутри docker-сети по HTTP и без заголовка X-Forwarded-Proto:
# без этого исключения Django отвечал бы 301 и проверка живости не проходила бы.
SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 60
# 60 секунд — только для проверки стенда: перед реальным релизом значение
# поднимают до года (31536000), отменить его в браузерах быстро нельзя.
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# В проде консольный бэкенд почты недопустим (Django проверяет это как mail.E001).
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": env("EMAIL_HOST", default="localhost"),
            "port": env.int("EMAIL_PORT", default=25),
            "username": env("EMAIL_USER", default=""),
            "password": env("EMAIL_PASSWORD", default=""),
            "use_tls": env.bool("EMAIL_USE_TLS", default=False),
        },
    },
}
