"""Права доступа к API сотрудников."""

from rest_framework.permissions import DjangoModelPermissions


class StrictDjangoModelPermissions(DjangoModelPermissions):
    """Как DjangoModelPermissions, но чтение тоже требует права view_<модель>.

    В DjangoModelPermissions для GET, HEAD и OPTIONS не требуется никаких прав:
    он проверяет только add, change и delete. Право view_ появилось в Django 2.1,
    а DRF ради обратной совместимости поведение не менял, поэтому список сотрудников
    остаётся открытым любому вошедшему. Здесь чтение закрыто явно.
    """

    perms_map = {
        **DjangoModelPermissions.perms_map,
        "GET": ["%(app_label)s.view_%(model_name)s"],
        "HEAD": ["%(app_label)s.view_%(model_name)s"],
    }
