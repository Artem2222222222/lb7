from django.contrib import admin
from django.db.models import Count

from .models import Department, Employee


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "employees_count")
    search_fields = ("name",)

    def get_queryset(self, request):
        # Считаем сотрудников одним запросом, иначе получился бы N+1 на каждый ряд.
        return super().get_queryset(request).annotate(employees_total=Count("employees"))

    @admin.display(description="сотрудников", ordering="employees_total")
    def employees_count(self, obj) -> int:
        return obj.employees_total


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("full_name", "position", "department", "hired_at")
    list_filter = ("position", "department")
    search_fields = ("full_name", "position")
    date_hierarchy = "hired_at"
    # Отдел выводится в списке — берём его тем же запросом.
    list_select_related = ("department",)
