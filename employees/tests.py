from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Department, Employee


class EmployeeApiLoggingTests(TestCase):
    """Создание и удаление сотрудника через API должны попадать в лог.

    После лабы №6 API сотрудников закрыто правами (StrictDjangoModelPermissions),
    поэтому запросы идут от суперпользователя: права у него есть, и тест по-прежнему
    проверяет логирование, а не авторизацию.
    """

    def setUp(self):
        self.department = Department.objects.create(name="Тестовый отдел")
        self.client.force_login(
            get_user_model().objects.create_superuser("root", "root@example.com", "pass12345")
        )

    def test_create_employee_is_logged(self):
        with self.assertLogs("employees.views", level="INFO") as captured:
            response = self.client.post(
                reverse("employee-list"),
                data={
                    "full_name": "Тестовый Сотрудник",
                    "position": "Специалист",
                    "hired_at": date(2026, 9, 1).isoformat(),
                    "department": self.department.id,
                },
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(
            any("Создан сотрудник" in message for message in captured.output),
            f"в логе нет записи о создании: {captured.output}",
        )

    def test_delete_employee_is_logged(self):
        employee = Employee.objects.create(
            full_name="Тестовый Сотрудник",
            position="Специалист",
            hired_at=date(2026, 9, 1),
            department=self.department,
        )

        with self.assertLogs("employees.views", level="WARNING") as captured:
            response = self.client.delete(reverse("employee-detail", args=[employee.id]))

        self.assertEqual(response.status_code, 204)
        self.assertTrue(
            any("Удалён сотрудник" in message for message in captured.output),
            f"в логе нет записи об удалении: {captured.output}",
        )
