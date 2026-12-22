from django.db import models


class Department(models.Model):
    """Отдел компании: у одного отдела много сотрудников (ForeignKey)."""

    name = models.CharField("название", max_length=100, unique=True)
    description = models.TextField("описание", blank=True)

    class Meta:
        verbose_name = "отдел"
        verbose_name_plural = "отделы"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Employee(models.Model):
    """Сотрудник компании — первая сущность предметной области."""

    full_name = models.CharField("ФИО", max_length=200)
    position = models.CharField("должность", max_length=100)
    hired_at = models.DateField("дата приёма")
    department = models.ForeignKey(
        Department,
        verbose_name="отдел",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employees",
    )

    class Meta:
        verbose_name = "сотрудник"
        verbose_name_plural = "сотрудники"
        ordering = ["full_name"]

    def __str__(self) -> str:
        return self.full_name
