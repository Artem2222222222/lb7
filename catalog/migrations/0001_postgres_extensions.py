"""Расширение pg_trgm нужно до создания триграммного индекса.

CREATE EXTENSION требует прав суперпользователя базы: в учебном контейнере
пользователь POSTGRES_USER — суперпользователь. На реальном сервере расширение
заранее ставит администратор БД, а операция просто ничего не делает
(CREATE EXTENSION IF NOT EXISTS).
"""

from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = []

    operations = [
        TrigramExtension(),
    ]
