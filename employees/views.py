import logging

from rest_framework import viewsets

from .models import Department, Employee
from .permissions import StrictDjangoModelPermissions
from .serializers import DepartmentSerializer, EmployeeSerializer

logger = logging.getLogger(__name__)


class EmployeeViewSet(viewsets.ModelViewSet):
    """CRUD для сотрудников: list, retrieve, create, update, destroy."""

    # Отдел нужен в каждом объекте — берём его тем же запросом, а не N+1.
    queryset = Employee.objects.select_related("department").order_by("full_name")
    serializer_class = EmployeeSerializer
    # Права как в admin, включая view_employee: покупатель список не увидит.
    permission_classes = [StrictDjangoModelPermissions]

    def perform_create(self, serializer):
        employee = serializer.save()
        # Параметры через %s, а не f-строка: логгер подставит их только если
        # сообщение действительно будет выведено.
        logger.info(
            "Создан сотрудник %s (id=%s), пользователь: %s",
            employee.full_name,
            employee.id,
            self.request.user,
        )

    def perform_destroy(self, instance):
        logger.warning(
            "Удалён сотрудник %s (id=%s), пользователь: %s",
            instance.full_name,
            instance.id,
            self.request.user,
        )
        instance.delete()


class DepartmentViewSet(viewsets.ModelViewSet):
    """CRUD для отделов."""

    queryset = Department.objects.all()
    serializer_class = DepartmentSerializer
    permission_classes = [StrictDjangoModelPermissions]
