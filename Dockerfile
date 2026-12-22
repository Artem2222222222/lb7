FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Какой набор зависимостей ставить: dev по умолчанию, prod — при сборке образа стенда.
ARG REQUIREMENTS=requirements/dev.txt

WORKDIR /app

# Сначала только список зависимостей: этот слой берётся из кеша,
# пока не менялись requirements — правка кода не переустанавливает пакеты.
COPY requirements/ requirements/
RUN pip install --no-cache-dir -r ${REQUIREMENTS}

COPY . .

# Приложение не должно работать от root.
RUN useradd --uid 1000 --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
