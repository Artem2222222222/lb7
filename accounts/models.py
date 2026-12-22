from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Свой пользователь: телефон и связь с карточкой сотрудника.

    Рекомендация Django — заводить свою модель пользователя сразу в новом проекте:
    позже AUTH_USER_MODEL уже не поменять без пересоздания базы.
    """

    phone = models.CharField("Телефон", max_length=20, blank=True)
    employee = models.OneToOneField(
        "employees.Employee",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="user",
        verbose_name="Карточка сотрудника",
    )

    def __str__(self) -> str:
        return self.username

    class Meta:
        verbose_name = "пользователь"
        verbose_name_plural = "пользователи"
