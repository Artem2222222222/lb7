# Многоэтапная сборка: у разработки и продакшена общая основа, но разное содержимое.
# Какой этап собирать, задаётся параметром target: dev в docker-compose.yml,
# prod в docker-compose.prod.yml.

# ---------- общая основа ----------
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Приложение не должно работать от root.
RUN useradd --uid 1000 --create-home app
WORKDIR /app

# ---------- образ для разработки: docker-compose.yml (target: dev) ----------
FROM base AS dev

# Сначала только список зависимостей: этот слой берётся из кеша,
# пока не менялись requirements — правка кода не переустанавливает пакеты.
COPY requirements/ requirements/
RUN pip install -r requirements/dev.txt

COPY . .
RUN chown -R app:app /app

USER app
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]

# ---------- сборка зависимостей для продакшена ----------
FROM base AS builder

# Зависимости ставятся в отдельную папку: всё, что нужно только для установки
# пакетов (кеш pip, компиляторы), остаётся в этом промежуточном этапе.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements/ requirements/
RUN pip install -r requirements/base.txt

# ---------- продакшен-образ: docker-compose.prod.yml (target: prod) ----------
FROM base AS prod

ENV PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings.prod

# Готовое окружение из builder: инструментов разработки в нём физически нет.
COPY --from=builder /opt/venv /opt/venv

# --chown вместо отдельного chown -R: файлы сразу принадлежат app,
# и лишний слой с копией всего кода не создаётся.
COPY --chown=app:app . .

# Папки под volume'ы создаются заранее с владельцем app: при первом подключении
# пустой volume наследует владельца, и приложение сможет туда писать.
RUN mkdir -p staticfiles media && chown app:app staticfiles media

USER app
EXPOSE 8000

# ENTRYPOINT выполняется всегда (сборка статики), CMD — аргументы по умолчанию,
# которые entrypoint запускает через exec "$@".
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "-c", "docker/gunicorn.conf.py"]
