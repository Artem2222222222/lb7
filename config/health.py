"""Проверка живости приложения для docker healthcheck и балансировщика."""

from django.db import connection
from django.http import JsonResponse

from config import __version__


def healthz(request):
    """Вернуть 200, только если отвечают и приложение, и база.

    Если база недоступна, cursor.execute выбросит исключение, Django вернёт 500,
    и healthcheck контейнера не пройдёт — обрабатывать ошибку отдельно не нужно.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok", "version": __version__})
