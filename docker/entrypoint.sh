#!/bin/sh
# Выполняется при каждом старте контейнера web: собирает статику в общий с nginx
# volume, затем передаёт управление команде из CMD (gunicorn).
set -e

python manage.py collectstatic --noinput

# exec заменяет процесс скрипта gunicorn'ом: он становится процессом №1
# и получает сигналы остановки от Docker.
exec "$@"
